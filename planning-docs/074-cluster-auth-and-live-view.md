# Plan 074: Cluster auth and live run view

> **Status: COMPLETED**

**Goal:** Require a bearer token on every cluster API route, derive tenant/owner/viewer from that token instead of request bodies and headers, isolate the control plane with an ingress NetworkPolicy, and make the per-run view live through an SSE feed while the static HTML stays the first paint.

**Size:** Large. Two HTTP surfaces (API and viz), a retention client, a new manifest, cookie-based EventSource auth, vendored Carbon input, docs amendments, and tests.

**Tech stack:** Python 3.12 stdlib `ThreadingHTTPServer` (`src/fabriek/cluster/api.py`, `src/fabriek/viz/cluster_views.py`), Kubernetes manifests (NetworkPolicy, Secret env), browser `EventSource`, vendored Carbon web components, pytest.

## Evidence

- `src/fabriek/cluster/api.py:179-190` dispatches `/health`, `/runs` (POST/GET), `/runs/claim` with no Authorization check. `:190-197` `GET /runs` takes `owner_id` from the query; `:203-209` `GET /runs/{id}` has no owner check; `:231-244` cancel and delete have no role or owner check. No token handling exists anywhere in the module.
- `src/fabriek/cluster/submit.py` submits `tenant_id`/`owner_id` from the caller body; `src/fabriek/cluster/workers.py:267,388,586` call `get_run` with no credential.
- `src/fabriek/viz/cluster_views.py:37-45` resolves the viewer from an `X-Fabriek-Viewer` header or `?viewer=` query - self-declared. `:90-102` filters reads on that id only, so two tenants sharing an owner id leak into each other.
- `src/fabriek/viz/server.py:463-464` serves `/events`; `:559` writes `text/event-stream` with 15s `:hb` heartbeats and `data: {json}\n\n` frames; `src/fabriek/viz/assets/page.js:914` uses `new EventSource("/events")`. `cluster_views.py:196-245` builds the page shell; `:263-284` renders the per-run panels from a one-shot snapshot.
- `src/fabriek/cluster/retention.py:76-90` builds `ApiClient(base_url)` with no token and calls `list_runs`/`delete_run`; `src/fabriek/cluster/manifests/60-retention-cronjob.yaml:18-26` sets only `FABRIEK_API_URL`, so auth would break nightly cleanup.
- `30-submission-api.yaml` and `50-viz.yaml` set `FABRIEK_BIND_HOST=0.0.0.0`; `30-submission-api.yaml` and `40-workers.yaml` mount `fabriek-tenant-secrets` (50-viz mounts none). No control-plane NetworkPolicy exists (only per-run policies rendered in `src/fabriek/cluster/k8s_backend.py`). The token Secrets this plan needs do not exist.
- `src/fabriek/cluster/viz_server.py:11-13` starts the viz from `FABRIEK_RUN_STORE`; `cluster/cli.py:41-50` runs a local cluster viz from `--store`. `run_store.py:153-168` supports `read_only=True`.
- `src/fabriek/viz/vendor/manifest.json:6-18` lists the vendored Carbon components; `src/fabriek/viz/server.py:47-50` serves only manifest names. `cds-text-input` is not vendored.
- `src/fabriek/cluster/k8s_backend.py:1054-1059,1083-1090` reads pod logs only after the pod finishes; `workers.py:461-466` records `log_ref` only on a terminal step row.
- `aidlc-docs/inception/requirements/unit-6-requirements.md` NFR-6.2 defers auth to network isolation only; `aidlc-docs/construction/unit-6/functional-design/frontend-components.md:36-37` promises a live per-run view with a SyncBackPanel branch and commit sha; `run_store.py:104-136` has no commit sha field yet (075 adds it).
- The dev kind cluster uses kindnet, which does not enforce NetworkPolicy (`aidlc-docs/construction/unit-6/dev-cluster-prep-runbook.md` has no CNI install), so the denial check needs Calico or a real cluster.

## Files

**Create:**
- `src/fabriek/cluster/manifests/15-control-plane-ingress.yaml` - default-deny ingress in `fabriek-system` plus a same-namespace allow.
- `tests/test_cluster_auth.py` - token map, 401/403 and role matrix, derived identity, cross-tenant isolation, cookie login, retention token.
- `tests/test_cluster_sse.py` - SSE content type, first frame, change frames, auth required, terminal close, no query viewer.

**Modify:**
- `src/fabriek/cluster/api.py` - token loading, constant-time compare, route guards, token-scoped reads, health exemption.
- `src/fabriek/cluster/submit.py` - send Authorization; body tenant/owner must match the token or be omitted.
- `src/fabriek/cluster/workers.py` - send Authorization on claim/heartbeat/state/step/branch/read; fail fast without `FABRIEK_API_TOKEN`.
- `src/fabriek/cluster/retention.py` - send the retention token; keep cleanup-before-delete ordering.
- `src/fabriek/engine/fanout.py` - `--api-token` / `FABRIEK_API_TOKEN`; identity flags optional but must match the token; fail fast.
- `src/fabriek/cluster/cli.py` - pass the token map to `fabriek cluster viz`.
- `src/fabriek/viz/cluster_views.py` - login/logout, cookie validation, token-derived tenant+owner, per-run SSE route, page JS, `cds-text-input` in `CARBON_SCRIPTS` (`cluster_views.py:30`, emitted by `_page` at `:196-199`).
- `src/fabriek/cluster/viz_server.py` - load the token map, fail fast.
- `src/fabriek/viz/vendor/manifest.json` - add the vendored text-input build.
- `src/fabriek/cluster/manifests/30-submission-api.yaml`, `40-workers.yaml`, `50-viz.yaml`, `60-retention-cronjob.yaml` - token Secret env, retention token.
- `tools/vendor_carbon_wc.py` - vendor `cds-text-input` (script already exists for the other components).
- `aidlc-docs/construction/unit-6/dev-cluster-prep-runbook.md` - kind with Calico so NetworkPolicy is enforced.
- `aidlc-docs/inception/requirements/unit-6-requirements.md` NFR-6.2; FD `business-logic-model.md`, `frontend-components.md`, `domain-entities.md`; infra `infrastructure-design.md` ID-5, `deployment-architecture.md`; `code/control-plane.md`, `code/reporting-and-viz.md`.
- `tests/test_submission_api.py`, `tests/test_cluster_views.py`, `tests/test_workers.py`, `tests/test_fanout_cluster.py`, `tests/test_cluster_retention.py`, `tests/test_cli_cluster.py`, `tests/test_vendor_carbon_wc.py` - tokens, new routes, vendor manifest.

**Read (context only):** `src/fabriek/engine/secrets.py`, `src/fabriek/core/config.py`, `src/fabriek/viz/assets/page.js`.

## Design

1. **Token map and roles.** The API assembles one map from two JSON env vars: `FABRIEK_API_TOKENS` (viewer entries) and `FABRIEK_SYSTEM_TOKENS` (worker and retention entries). Shape: `{"<token>": {"tenant_id": "...", "owner_id": "...", "role": "viewer"|"worker"|"retention", "scope": "tenant"|"all"}}`; `scope` defaults to `tenant`. Duplicate token keys across the two vars fail startup. Compare with `hmac.compare_digest` over every entry. Missing or invalid tokens get 401 with `WWW-Authenticate: Bearer`; only `/health` is exempt. Workers and retention hold a single token in `FABRIEK_API_TOKEN`, one entry selected from their map at deploy time.
2. **Route matrix.** `/health`: none. `POST /runs`: viewer (own identity) or worker. `GET /runs`: viewer scoped to its owner AND tenant; worker scoped to its tenant; retention lists its tenant, or every run when `scope: all`. `POST /runs/claim`: worker, and the claim query filters `tenant_id = token.tenant_id` (or every tenant for `scope: all`). `GET /runs/{id}`: viewer if tenant+owner match; worker/retention if tenant matches (or `scope: all`). The viewer response carries the run's steps, the viewer's only step source; `/runs/{id}/steps` stays worker-only. `GET/POST /runs/{id}/steps`, `heartbeat`, `state`, `branch`: worker, tenant-checked. `POST /runs/{id}/cancel`: viewer if tenant+owner match; worker/retention if tenant matches. `DELETE /runs/{id}`: retention (tenant or all) or worker (own tenant). Viewer tokens cannot claim or mutate; a tenant-A worker cannot claim, read, cancel, or delete a tenant-B run; tests pin the matrix.
3. **Token is the identity.** Submit derives tenant/owner from the token; a body that disagrees is 403; an omitted body pair is filled from the token. Reads filter on tenant AND owner everywhere - `ClusterViewData` and `GET /runs` both. Tests include two tenants sharing an owner id and a cross-owner delete.
4. **Secrets and env wiring.** `fabriek-viewer-tokens` (key `tokens`, the viewer map) mounts as `FABRIEK_API_TOKENS` in the API and the viz. `fabriek-system-tokens` (key `tokens`, the worker+retention map) mounts as `FABRIEK_SYSTEM_TOKENS` in the API only. `fabriek-worker-token` (key `token`) mounts as `FABRIEK_API_TOKEN` in workers; `fabriek-retention-token` (key `token`) mounts as `FABRIEK_API_TOKEN` in retention. The viz never sees system tokens. The operator creates all four Secrets in the bootstrap step (`deployment-architecture.md`), one `kubectl create secret generic` per Secret. No container starts without its Secret; a missing one is a loud CreateContainerConfigError during the deploy runbook.
5. **Viz cookie session.** `GET /login` renders a form with the vendored `cds-text-input`; `POST /login` validates the token and sets `fabriek_session` (HttpOnly, SameSite=Strict, Path=/) to the token value; `POST /logout` clears it. `/login` and `/vendor/*` are unauthenticated (the shell must render); every other route requires the cookie and derives the viewer from the token, including the JSON routes `/runs/data` and `/reporting/data`. No `?viewer=` or `X-Fabriek-Viewer` is accepted. Rejected: Authorization headers (EventSource cannot set them), token in query (leaks in logs), signed session ids (no extra value for a read-only internal surface).
6. **SSE per-run feed.** `/runs/<id>/events` streams `text/event-stream`: the first frame is the full snapshot (run state, timeline, gate verdicts, stored log tail, sync-back branch and commit sha when present, `lease`, `re_adopted`), then only changed frames from a 1s server-side poll of the view-data source, with `:hb` every 15s and a terminal frame that closes the stream; the page JS calls `source.close()` on the terminal frame. The HTML route remains the first paint. The feed is built on the view-data interface (`ClusterViewData` today, the API client after 075) with a fake source in tests, so the 075 rewire does not change the transport. Live pod-log tailing is not available in this unit: logs are stored when a step ends (`k8s_backend.py:1054-1059`); 075 owns the producer: the worker streams pod output into the run log file while a step runs, and this unit's feed reads the growing file, so the viz gains no cluster access. The FD log-pane promise is recorded against 075. Rejected: client polling every 2s (duplicates the local pattern), WebSockets (not already used).
7. **Ingress isolation with enforcement.** `15-control-plane-ingress.yaml` denies all ingress in `fabriek-system` and allows only pods in that namespace. `kubectl port-forward` remains the operator path (verify; kubelet traffic is not pod-to-pod). The dev kind config gains Calico (disable the default CNI) in the prep runbook, and the tests include a negative check from a neutral namespace with unrestricted egress (`default`), not a sandbox namespace whose own policy already blocks egress: a pod there cannot reach `fabriek-submission-api:8080`. Rejected: per-workload policies (the namespace boundary is the seam), relying on ClusterIP alone (any pod can reach it).
8. **Fail fast everywhere, without breaking direct-store mode.** The API, viz, workers, and cluster submission raise a loud startup/submission error when their token or map is absent or malformed. Retention fails fast only in API mode (`--api-url`); `fabriek cluster retention --store` keeps working without a token (its direct-store contract is tested). Tests pin each entry point and the `--store` exception.
9. **CLI contract.** `--api-token` (or `FABRIEK_API_TOKEN`) is required for cluster submission; `--tenant/--owner` stay accepted (NFR-6.1 additive) but are optional and must match the token when supplied. The pins that change: `tests/test_submission_api.py:66` (`test_submit_without_tenant_is_400`) and `tests/test_fanout_cluster.py:47`, which currently require tenant/owner; both move to token-derived identity.
10. **Docs are part of the unit.** NFR-6.2 becomes: bearer token on every route, token-derived identity, ingress NetworkPolicy, port-forward only. The FD viewer section loses the self-declared language; `domain-entities.md` records the token-derived viewer; the per-run view section describes SSE. Infra ID-5 gains the ingress policy; the deployment network model records the two token Secrets and the bootstrap step.

## Dead code to remove

`viewer_from`'s header/query acceptance and every pin of `?viewer=`/`X-Fabriek-Viewer` are removed. The dev agent MUST run its own sweep: grep for `X-Fabriek-Viewer`, `viewer_from`, `query.get("viewer")`, "self-declared", "network isolation only", and "live per-run view" across `src/`, `tests/`, and docs; delete or update each hit. `FABRIEK_VIEWER` does not exist in the tree - do not add it. This list is a floor, not the set.

## Assumptions

- Verified: the local viz already streams SSE with 15s heartbeats and `data:` frames (`server.py:463-464,559`; `page.js:914`).
- Verified: `RunStore` supports read-only opens (`run_store.py:153-168`).
- Verified: kindnet does not enforce NetworkPolicy; Calico is required in the dev cluster (kind docs; prep runbook has no CNI).
- Unverified: `kubectl port-forward` is unaffected by the ingress NetworkPolicy - resolved by the verification plan's port-forward smoke; if blocked, add a node-CIDR allow and record it.
- Unverified: EventSource sends SameSite=Strict cookies for same-origin requests in the browsers used - standard behaviour; resolved by the browser smoke step.
- Unverified: the vendored `cds-text-input` build works without extra theme CSS - resolved by the login-page render check and the vendor manifest test.

## Tests

- `tests/test_cluster_auth.py`: missing token 401; wrong token 401; viewer submits and reads its own runs; worker claims; viewer cannot claim; viewer cannot read another owner's run; viewer cannot delete another owner's run; two tenants sharing an owner id stay isolated; body tenant/owner mismatch 403; omitted body identity filled from the token; login sets an HttpOnly cookie; logout clears it; retention token lists and deletes (tenant-scoped and `scope: all`); a tenant-A worker cannot claim or read a tenant-B run; each entry point fails fast without its token (retention only in API mode).
- `tests/test_cluster_sse.py`: 401 without a cookie; content-type `text/event-stream`; first frame is a full snapshot; a change produces one changed frame; `:hb` heartbeat; terminal frame closes the stream; lease and commit sha (when present) are in the frame; no query viewer.
- `tests/test_cluster_views.py`: no viewer from query or header; pages and the JSON routes `/runs/data` and `/reporting/data` redirect (or 401) without a cookie; the existing `/reporting/data?viewer=o1` test moves to the cookie; `/login` and `/vendor/*` render unauthenticated.
- `tests/test_cluster_retention.py`: retention sends the token; cleanup-before-delete ordering preserved.
- `tests/test_workers.py`, `tests/test_fanout_cluster.py`, `tests/test_submission_api.py`: every client constructor and request sends a token; identity is token-derived.
- `tests/test_cli_cluster.py`: manifests mount the two Secrets via `secretKeyRef`; the ingress NetworkPolicy exists and selects the control-plane pods; generated HTML carries no `?viewer=`.
- `tests/test_vendor_carbon_wc.py`: the vendor manifest includes `cds-text-input`; `tests/test_cluster_views.py` asserts the page wires it.

## Verification plan

1. `pytest tests/test_cluster_auth.py tests/test_cluster_sse.py tests/test_cluster_views.py tests/test_cluster_retention.py tests/test_submission_api.py tests/test_workers.py tests/test_fanout_cluster.py tests/test_cli_cluster.py -q`.
2. Full suite `pytest tests/ -m "not docker" -q` and `pytest tests/ -m docker -q`.
3. Local smoke: token map in env; `curl /health` 200; `curl /runs` without a token 401; viewer token 200; mismatched owner 403; cross-owner read 403.
4. Kind smoke with Calico: install the control plane, port-forward the viz, log in, open a seeded run, confirm frames arrive and the port-forward works; create a pod in a neutral namespace with unrestricted egress (`default`) and confirm it cannot reach the API. Also confirm a sandbox pod still resolves DNS and reaches `host.docker.internal:6443` through its egress allowlist, proving Calico enforces the existing per-run policy as well as the new ingress policy. A live progressing run is exercised after 075 lands (this unit's feed is verified against a seeded store).
5. `python tools/check_image_pins.py` and `tests/test_repo_ascii.py`.

## Out of scope

Entra/SSO, TLS, per-user RBAC beyond viewer/worker/retention roles, CSRF tokens (the viz has no state-changing routes beyond login/logout), audit logging of auth failures (follow-up), a multi-tenant token provisioning UI, live pod-log tailing (075).

## Sequencing

074 before 075: it changes the API contract (Authorization) and the view-data contract that 075 rewires. 075 makes the log pane live. 076 lands after 075 (it rewrites `50-viz.yaml`, `test_auth.py`, and the viz read path); 074 is first.

## Decisions (recorded ready)

1. Bearer token map merged from `FABRIEK_API_TOKENS` and `FABRIEK_SYSTEM_TOKENS`, fail fast, constant-time compare, `/health` exempt; workers/retention hold a single token.
2. Token-derived tenant/owner; body mismatch 403; a complete route/role matrix; viewer, worker, and retention roles.
3. Four Secrets: viewer map (API+viz), system map (API), worker token, retention token; operator bootstrap step.
4. HttpOnly SameSite=Strict cookie for the viz; login form with vendored `cds-text-input`; `/login` and `/vendor/*` unauthenticated; no header or query viewer.
5. SSE per-run feed on the view-data interface: full first frame, changed frames, 15s heartbeat, terminal close, lease and conditional commit sha; HTML first paint stays.
6. Default-deny ingress NetworkPolicy on `fabriek-system`, Calico in the dev kind cluster, negative denial test, port-forward verified.
7. Every entry point fails fast without its token; retention's direct-store mode is exempt.
8. CLI token additive; `--tenant/--owner` optional and must match.
9. NFR-6.2, the FD, the infra design, and the deployment docs are amended in the same change.

## Review findings (recorded ready)

Round 1 (two subagents, structure and assumptions). All findings applied.

| ID | Severity | Finding | Disposition |
| --- | --- | --- | --- |
| A1/S2/S3 | Critical | Reads and mutations trusted request identity (`?owner_id`, header, body); no tenant filter | Decision 2/3: full route matrix, tenant+owner scoping, cross-tenant tests |
| A2 | Critical | SSE frame omitted lease and commit sha; Goal contradicted the HTML first paint | Decision 6: frame schema includes both; Goal reworded; commit sha conditional on 075 |
| A3/S1 | Important | Retention client unauthenticated; CronJob had no token | Files + decision 3/7: retention role/token, manifest, tests |
| A4 | Important | No Secret provisioned for the token env | Decision 3: two named Secrets and a bootstrap step |
| A5 | Important | Live smoke assumed a progressing run before 075 | Verification 4: seeded store; live run after 075 |
| A6 | Important | Store-poll SSE unstable across the 075 API-client rewire | Decision 6: SSE on the view-data interface, fake source in tests |
| A7 | Important | Worker tokens need reads but were not granted | Route matrix: worker reads |
| A8/S5/S6 | Important | Callers not covered (tests, `fabriek cluster viz`) | Files list every caller; token params added |
| A9/S14 | Important | `cds-text-input` not vendored; login/vendor auth unspecified | Decision 4: vendor it; both routes unauthenticated |
| A10 | Important | Live log pane cannot update from the store | Decision 6: logs appear at step completion; live tailing assigned to 075 and recorded |
| A11/S8 | Important | NetworkPolicy never tested; kind does not enforce | Decision 7: Calico, negative test |
| A12/S11 | Important | EventSource reconnects after a terminal close | Decision 6: terminal frame + `source.close()` |
| A13/S4 | Important | CLI identity flags contradicted token identity | Decision 9: optional, must match; old test pin updated |
| A14/S13 | Important | Docs omitted | Decision 10: all files named; sweep terms added |
| A15/S9 | Important | Viz received worker tokens | Decision 3: viewer/system Secrets split |
| A16/S7 | Important | Fail-fast missing at entry points | Decision 7 + tests |
| A17/S10/S12/S18/S19 | Minor | Flag location, test placement, sequencing, missing sweep term, panel wording | File list, tests, Sequencing, sweep section, wording fixed |

### Round 3 - confirmation (structure/coverage)

| ID | Severity | Finding | Disposition |
| --- | --- | --- | --- |
| C1 | Critical | Retention cannot list runs: the matrix gave `GET /runs` to viewer and worker only | Decision 2: retention lists tenant-scoped or `scope: all`; test pins both |
| C2 | Critical | `CARBON_SCRIPTS` lives in `cluster_views.py:30`, not `server.py`; wrong test file and wrong manifest evidence | Files/Tests/Evidence corrected: `cluster_views.py`, `test_vendor_carbon_wc.py`, bind/mount facts fixed |
| I3 | Important | Token env topology contradictory (one map vs two Secrets vs single worker token) | Decision 1/4: two maps merged by the API, single `FABRIEK_API_TOKEN` for workers/retention, four named Secrets |
| I4 | Important | Worker tenant scope unspecified; a tenant-A worker could claim tenant-B runs | Decision 2: claim filter and every worker mutation are tenant-checked; test added |
| I5 | Important | NetworkPolicy denial test confounded by the sandbox's own egress policy | Decision 7/Verification 4: probe from a neutral namespace with unrestricted egress |
| I6 | Important | JSON routes `/runs/data`, `/reporting/data` escaped the cookie rule | Decision 5/Tests: every route requires the cookie; the `?viewer=` test moves to the cookie |
| I7 | Important | Retention fail-fast breaks `--store` mode | Decision 8: fail-fast only in API mode; `--store` tested |
| I8 | Important | The named CLI test pins do not exist as described | Decision 9 names `test_submission_api.py:66` and `test_fanout_cluster.py:47` |

### Round 3 - assumptions confirmation

| ID | Severity | Finding | Disposition |
| --- | --- | --- | --- |
| C1 | Critical | Live log tailing was assigned to 075, whose out-of-scope excluded it | Decision 6 now names 075 as the producer (worker streams pod output into the run log file); this unit's feed reads the growing file |
| C2 | Critical | The commit sha was attributed to 075, which added no field | 075 now records `Run.commit_sha` after the push (Decision 5 and the migration) |
| C3 | Critical | Retention could not list runs | Already fixed in the structure round (route matrix gives retention `GET /runs`) |
| I4 | Important | Two Secrets could not both fill one token map; workers had no single token | Already fixed in the structure round (separate viewer/system maps; single `FABRIEK_API_TOKEN` for workers and retention) |
| I5 | Important | The viewer had no step route after 075 | `GET /runs/{id}` now returns the run plus steps for the viewer; `/steps` remains worker-only |
| I6 | Important | Worker tenant scope was unresolved | Already fixed in the structure round (claim and mutations are tenant-checked) |
| I7 | Important | 076 sequencing contradicted its own plan | Sequencing now states 076 lands after 075 |
| I8 | Important | Carbon text-input pointed at a nonexistent symbol | Already fixed in the structure round (`CARBON_SCRIPTS` in `cluster_views.py:30`) |
| I9 | Important | Calico would also activate the existing sandbox egress policies, untested | Verification 4 adds the positive egress check (DNS plus `host.docker.internal:6443` from a sandbox pod) |

## Implementation notes (applied)

Files beyond the Create/Modify lists above, recorded so the artifact matches the
delivered tree:

- `src/fabriek/cluster/auth.py` - new shared token-map/identity module used by
  both the API and the viz (cohesion: one constant-time comparison and one
  route matrix).
- `src/fabriek/cluster/run_store.py` - `list_runs` and `claim_run` gain an
  optional `tenant_id` filter so reads and claims are tenant-scoped.
- `src/fabriek/viz/assets/text-input.js` - the login input shim, served from
  `/assets/text-input.js`. The real Carbon `text-input` bundle is not vendored
  in this change: fetching it needs the network, and the previously committed
  hand-written bytes were recorded under the Carbon `2.65.0` manifest, which
  misstated provenance. The shim now lives outside the Carbon vendor tree so
  `vendor/manifest.json` only records upstream bytes and
  `tools/vendor_carbon_wc.py --check` stays truthful.

Historical AI-DLC records (`aidlc-docs/construction/plans/`,
`aidlc-docs/inception/requirements/unit-6-requirement-verification-questions.md`,
`aidlc-docs/audit.md`) still contain the superseded "network isolation only" and
"self-declared" language as immutable history; the normative docs named in the
Files list carry the token-derived model.
