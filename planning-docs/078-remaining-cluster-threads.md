# Remaining cluster threads - hardening follow-up - Plan

> **Status: COMPLETED**

**Goal:** Close the fourteen Copilot review threads on PR #3 that no landed plan
covers, applying the parts of the unconstructed plan 076 that are still needed
(engine image hygiene, path containment, reporting window, lease display,
test-auth identity, rollout/retry) and fixing the four gaps no plan covers
(cluster dry-run, run-state query validation, worker scale-down safety, git
input validation).

**Size:** Medium. Ten decisions across backend, manifests and viz markup, no
new components, mostly small edits to files that already exist. The riskiest
piece is the test-auth identity split, because it changes which Kubernetes
identity the k8s-boundary tests run under.

**Tech stack:** Python 3.12 (`src/fabriek/cluster/`, `src/fabriek/engine/`),
Kubernetes manifests (`src/fabriek/cluster/manifests/`), stdlib-served viz HTML
(`src/fabriek/viz/cluster_views.py`), pytest. Kubernetes client
`kubernetes==36.0.3` (the `[cloud]` extra, TS-6.1).

## Evidence

PR #3 (head `ea01c80`) carries fourteen open Copilot review threads after plans
074 and 075 landed. Verified against the tree at `ea01c80`:

**Engine image (threads 5385, 5454).**
- `.dockerignore` excludes `.git`, `.github`, `.venv`, `.venv-sandbox`,
  `__pycache__`, `*.pyc`, `.pytest_cache`, `aidlc-docs`, `planning-docs`,
  `docs`, `tests`, `build`, `dist`, `*.egg-info`; no `.env` pattern of any
  kind, so a developer `.env` in the build context would be copied into the
  image by `COPY . /src`.
- `Dockerfile.engine` starts `FROM python:3.12-slim` (floating tag), copies the
  whole context to `/src`, installs `/src[cloud]`, sets `WORKDIR /workspace`
  and never sets `USER`, so the control plane runs as root.
- None of `30-submission-api.yaml`, `40-workers.yaml`, `50-viz.yaml`,
  `60-retention-cronjob.yaml` sets `fsGroup`, so a non-root process could not
  write the run-store or run-data volumes.

**API rollout (thread 6728).** `30-submission-api.yaml` sets `replicas: 1` and
no strategy, so the default RollingUpdate can run two API pods (two SQLite
writers) during a deploy. `src/fabriek/cluster/workers.py` `ApiClient`
(lines ~166-215) converts `urllib.error.HTTPError` to `ApiClientError` but
lets `URLError`/`ConnectionResetError` escape, so a worker mid-step fails when
the API pod is replaced.

**Path containment (thread 8154).** `src/fabriek/viz/cluster_views.py`
`audit_events` (lines ~129-134) reads `run.overrides["audit_path"]` as a
filesystem path with no validation, and `run_logs` (lines ~146-163) reads each
`step.log_ref` the same way. `audit_path` is submitter-controlled (it travels
in the `POST /runs` overrides, `api.py:84`); `log_ref` is worker-written
(`workers.py:532`/`537`, backend `_write_step_log` at `k8s_backend.py`
~1153-1160) behind the worker-only `record_step` route, so its containment is
defense-in-depth rather than a submitter surface.
`src/fabriek/cluster/workers.py` `_default_report` (defined line 892; the
`audit_path` read is lines ~901-906) and `_backend_from_run` (line ~911)
likewise trust `overrides["audit_path"]`.

**Reporting window (threads 8897, 8956).**
`src/fabriek/viz/cluster_views.py` `render_reporting` (line 425) emits a
`<select data-testid="time-window-filter">` with a `custom` option (lines
441-447) and no form or handler. The `/reporting` route (lines ~616-631)
computes `days=_window(query)` (`_window` at line 733), passes it to
`reporting_rows` for the cards, then builds the drilldown `by_repo` from ALL
runs with no cutoff, so the two halves disagree.

**Snapshot lease (thread 9004).** `snapshot_payload` (lines ~234-237) sets
`"lease": {"held": run.worker_id is not None, ...}`, which stays true after a
run completes; `lease_held(run)` (lines 68-70) is already terminal-aware and
used by the per-run page, but not by the snapshot.

**Test-auth identity (threads 8618, 8689, 8730).**
`src/fabriek/cluster/test_auth.py`:
- `ROLE_RULES` (lines ~21-32) grants pods, PVCs, configmaps, pods/exec,
  pods/log and jobs only. It does not grant namespaces, service accounts,
  roles, role bindings, secrets or network policies, yet the k8s tests create
  fresh namespaces and RBAC objects (`tests/test_k8s_backend.py:199`,
  `tests/test_workers.py:510`, `tests/test_cluster_secret_provider.py:80`).
- `_ca_data` (lines ~128-141) prefers `configuration.ssl_ca_cert` but falls
  back to `configuration.cert_file`, the CLIENT certificate, which is not a CA
  bundle.
- The create loop (lines ~165-169) treats a failure as "already exists" only
  when the exception class name contains `AlreadyExists`; `kubernetes.utils`
  raises `FailToCreateError`, whose class name never matches, so a second
  re-mint into an existing namespace always fails.
- `K8sBackendConfig` (in `src/fabriek/cluster/k8s_backend.py`, lines 691-710)
  has no `manage_namespace` field;
  `ensure_namespace()` always reads-or-creates the namespace, so a minted
  identity that cannot create namespaces cannot even use a prepared one.

**Cluster dry-run (thread 8067).** `src/fabriek/engine/fanout.py`: `_run_fanout`
dispatches to `_submit_cluster` (lines ~596-610) before the
`if args.dry_run: print(render_plan(plan)); return 0` branch, and
`_submit_cluster` (lines ~612-655) posts with `submit_all`. So
`--cluster --dry-run` submits real runs.

**Run-state query (thread 8308).** `src/fabriek/cluster/api.py` `GET /runs`
(lines ~276-284) builds `states = [RunState(value) for value in ...]`
unwrapped; a bad value escapes as a `ValueError` and becomes a 500. The
handler converts `ApiError` only (line 190); `transition` already wraps
`RunState` (lines 100-104).

**Autoscaler scale-down (thread 5733).** The API patches the worker Deployment
replicas on pending depth; the ReplicaSet controller scales down by deleting
the newest pod, which can be the pod currently running a step. No worker pod
carries `controller.kubernetes.io/pod-deletion-cost`, and `10-rbac.yaml` has
no pods patch grant for the worker identity.

**Git input validation (thread 6196, residual).**
`src/fabriek/cluster/api.py` `SubmissionApi.submit` (lines ~72-89) passes
`repo_url` and `git_ref` through with no format validation (`submit_run` at
`run_store.py:349-360` only checks `repo_url` non-empty; `git_ref` is not
checked at all), and `git_sha` travels in
`overrides["git_sha"]` (set by `submit.py:183`, read by the worker at
`workers.py:1020`) with no validation either.
`src/fabriek/cluster/git_ops.py` `clone_workspace` already uses
`git clone -- <url> <dest>` and `authenticated_url` refuses ssh remotes, but
`git checkout --detach str(target)` has no `--end-of-options`, so a ref
beginning with `-` reaches git as an option. Local verification: git 2.54.0
accepts `git checkout --detach --end-of-options HEAD`.

## Files

**Create:**
- `tests/test_engine_image.py` (engine image hygiene and fsGroup assertions)

Every other change lands in an existing file.

**Modify:**
- `.dockerignore` (add `.env`, `.env.*`, `**/.env`, `**/.env.*`, `*.env`, `.envrc`)
- `Dockerfile.engine` (pinned base digest, non-root user 1000, HOME, chown, USER)
- `src/fabriek/cluster/manifests/30-submission-api.yaml` (Recreate strategy, fsGroup 1000)
- `src/fabriek/cluster/manifests/40-workers.yaml` (fsGroup 1000, `FABRIEK_POD_NAMESPACE` from fieldRef)
- `src/fabriek/cluster/manifests/50-viz.yaml` (fsGroup 1000)
- `src/fabriek/cluster/manifests/60-retention-cronjob.yaml` (fsGroup 1000)
- `src/fabriek/cluster/manifests/10-rbac.yaml` (worker pods get/patch Role in fabriek-system)
- `src/fabriek/cluster/api.py` (validate repo_url/git_ref on submit; 400 on unknown state)
- `src/fabriek/cluster/run_store.py` (repo_url/git_ref validators beside `validate_run_id`)
- `src/fabriek/cluster/git_ops.py` (workspace containment helper; `--end-of-options` on checkout; `git_ref` and overrides `git_sha` validation)
- `src/fabriek/cluster/workers.py` (ApiClient retry policy; audit-path containment in both readers and the cleanup bypass; deletion-cost helper)
- `src/fabriek/cluster/k8s_backend.py` (`manage_namespace` config field, delete gating)
- `src/fabriek/cluster/test_auth.py` (extended Role, CA handling, FailToCreateError, namespace reuse)
- `src/fabriek/viz/cluster_views.py` (containment on reads; reporting form and windowed drilldown; terminal-aware snapshot lease)
- `src/fabriek/engine/fanout.py` (cluster-mode dry-run branch before submission)
- `tests/conftest.py` (`k8s_test_namespace()` helper)
- `tests/test_cli_cluster.py` (Recreate strategy assertion; test-auth CA, FailToCreateError and Role assertions)
- `tests/test_k8s_backend.py` (manage_namespace cases, namespace helper)
- `tests/test_workers.py` (retry, containment, deletion cost, namespace helper, https repo_url fixtures)
- `tests/test_cluster_secret_provider.py` (prepared-namespace path; move the `ROLE_RULES` no-secrets assertion to `build_worker_role`)
- `tests/test_cluster_views.py` (containment incl. the moved `log_ref` fixture, reporting form and drilldown, snapshot lease)
- `tests/test_submission_api.py` (input validation, state query, https repo_url fixtures)
- `tests/test_cluster_auth.py` (https repo_url fixtures)
- `tests/test_cluster_retention.py` (retention client retries; cleanup deletes despite a bad audit path)
- `tests/test_fanout_cluster.py` (dry-run does not submit)
- `tests/test_cluster_git_ops.py` (`--end-of-options`, overrides `git_sha`)
- `aidlc-docs/construction/unit-6/code/deployment.md` (engine image build, non-root cutover)
- `aidlc-docs/construction/unit-6/infrastructure-design/deployment-architecture.md` (same, plus FABRIEK_TEST_NAMESPACE)
- `aidlc-docs/construction/unit-6/dev-cluster-prep-runbook.md` (FABRIEK_TEST_NAMESPACE, test-auth re-mint)

**Delete:** none.

**Read (context only):**
- `src/fabriek/cluster/deploy.py` (manifest validation and apply path)
- `src/fabriek/cluster/secret_provider.py` (secrets the sandbox Role must NOT gain)
- `tests/test_e2e_fixtures.py` (pipeline fixture secret handling)
- `src/fabriek/engine/fanout.py` call sites of `_submit_cluster`
- `src/fabriek/viz/assets/page.js` (existing client polling/stream patterns for carbon markup)

## Design

Rejected alternatives are stated so the dev agent does not re-litigate them.

### Decision 1: Engine image hygiene (threads 5385, 5454)

- `.dockerignore` gains `.env`, `.env.*`, `**/.env`, `**/.env.*`, `*.env`,
  `.envrc`. The engine image must never bake a local env file into a layer.
- `Dockerfile.engine` pins the base:
  `FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016`
  (multi-arch index digest fetched from the Docker Hub registry API on
  2026-12-03; the digest is identical on Apple silicon and CI).
- The image creates `fabriek` with uid/gid 1000, `HOME=/home/fabriek`,
  `chown`s `/src` and `/workspace`, and ends with `USER 1000`. The CI
  `engine-image` job builds the image and smoke-imports
  `kubernetes, fabriek.cluster.workers`, so it proves the non-root image
  still works.
- All four control-plane manifests gain pod-level
  `securityContext: {fsGroup: 1000}` so the uid-1000 engine can write the
  run-store PVC (API) and run-data PVC (workers, viz, retention).
- Cutover rule from AGENTS.md (no tightening without deletion instructions):
  before the first non-root deploy the operator scales the four control-plane
  workloads to zero (while root processes still run they can recreate
  root-owned WAL/SHM or `cluster/` files after the delete), deletes the
  root-owned SQLite file and its WAL/SHM siblings from the run-store volume
  (which holds only `runs.sqlite`), deletes the root-owned `cluster/`
  directory from the run-data volume (the two volumes are distinct; both
  mount at `/var/lib/fabriek` in their respective workloads), then applies the
  non-root manifests. The docs steps in `code/deployment.md` and
  `deployment-architecture.md` carry the commands.
- Rejected: running as root with `fsGroup` absent (fails the review thread and
  loses least privilege), and a floating `python:3.12-slim` tag (supply-chain
  drift; the repo pins sandbox images by digest, so the engine image follows
  the same rule).

### Decision 2: API rollout and client retry (thread 6728)

- `30-submission-api.yaml` sets `strategy: {type: Recreate}`. SQLite has one
  writer; overlapping pods would corrupt it.
- `workers.ApiClient` classifies a transport failure before retrying:
  - definitely never sent (`URLError` whose reason is `ConnectionRefusedError`
    or `socket.gaierror`): retried for every method, including submission,
    with bounded backoff (8 attempts, 0.5s doubling, capped at 4s, about 20s
    of total backoff: enough to ride out a Recreate gap);
  - `ConnectionResetError` / `http.client.RemoteDisconnected` (the request may
    have reached the server): retried only for GET/read calls. POST and DELETE
    surface the error, so a retried submission cannot create a duplicate run
    (`submit_run` inserts a fresh uuid per accepted request) and a replayed
    `record_step` cannot append duplicate rows.
  `HTTPError` is still converted to `ApiClientError` immediately (a 4xx/5xx
  answer from a live server is not a transport blip).
- A reset during a mutating worker call is not blindly retried: the worker
  reconciles after the transport error by re-reading the run or step with a
  GET (which does retry). If the mutation is already reflected (the run
  claimed by this worker, the step row present, the run in the target state)
  the call is treated as applied; otherwise the error surfaces. No duplicate
  row and no false failure.
- `Worker.loop` catches an exhausted claim retry (and a transport error during
  claim), logs it, and backs off to the next poll instead of exiting the
  process; a run that is genuinely unreachable stays SUBMITTED for the next
  attempt.
- `workers.ApiClient._request` is the single client every caller shares:
  workers directly, retention via `from .workers import ApiClient`
  (`retention.py:79`), viz via the `api_client.py` re-export
  (`api_client.py:15`), and the cluster submission path in
  `src/fabriek/engine/fanout.py:654` through `submit_all`. The retry policy
  lives there once; no second client and no change to `api_client.py`.
- Rejected: RollingUpdate with a readiness gate (still two SQLite writers
  during the overlap), unbounded retries (a dead API would hang a worker
  forever), and retrying POST resets on the theory that a duplicate is
  cheaper than a failure (a duplicate run costs a full re-execution and
  corrupts the landing page's run list).

### Decision 3: Audit and log path containment (thread 8154)

- One helper next to `run_workspace_dir`/`run_audit_path` in
  `git_ops.py`: `contained_run_path(run_id, candidate)` resolves the candidate
  and requires it to be inside `run_workspace_dir(run_id)`; any other path
  raises `ValueError` naming both paths.
- `workers.py` applies the helper in both places it reads
  `overrides["audit_path"]`: `_backend_from_run` (line ~911) fails the run
  loudly with the containment message before it builds `K8sBackendConfig`,
  and `_default_report` (line 892; the audit read at ~901-906) treats an
  outside path as absent and reads only `run_audit_path(run_id)`, so the
  report never opens a submitter path. Neither silently rewrites the stored
  value.
- `cluster_views.audit_events` and `run_logs` treat an outside path as absent
  data: no read, empty result, one warning log line. Reads never throw a 500
  for submitter data.
- `cleanup_run_resources` must never be blocked by the strict check: it builds
  its backend through `_backend_from_run`, so that factory gains a
  `strict=False` mode for cleanup that falls back to `run_audit_path(run_id)`.
  Retention then deletes the namespace, PVC and logs even when the run's
  submitter set a bad `audit_path`; no run is skipped because of it.
- `tests/test_cluster_views.py`'s existing fixtures move their files under
  `run_workspace_dir(run_id)` (both `overrides={"audit_path": ...}` and the
  `log_ref` recorded at line ~273); the test sets
  `FABRIEK_CLUSTER_WORKSPACES` to its temp root so the run directory is
  isolated.
- Tests cover `..`, an absolute path, a symlink escape and a path inside the
  shared root but in ANOTHER run's directory.
- Rejected: trusting the store (the submitter writes `overrides`), and
  dropping `audit_path` from overrides entirely (the worker needs it to write
  inside its own run directory).

### Decision 4: Reporting window form and drilldown (threads 8897, 8956)

- The window control becomes a GET form:
  `<form method="get" action="/reporting" data-testid="window-form">` with a
  native `<select name="window">` offering 7/30/90 and a native submit button
  labelled "Apply". The inert `custom` option is removed. Native controls are
  the established precedent where Carbon has no vendored component (077);
  Carbon stays everywhere else on the page.
- The drilldown is filtered by the same cutoff as the cards. One
  `ClusterViewData` helper returns the windowed runs once, and the route
  builds both the aggregates and `by_repo` from that single filtered set, so
  the two halves cannot drift.
- The route keeps defaulting to 30 for a missing, non-integer or
  out-of-window value.
- Tests: the form, `name="window"`, the three options and no `custom`; a
  route-level test where a run older than the window disappears from both the
  cards and the drilldown; a valid `?window=7` narrows both.
- Rejected: a JavaScript handler (no client JS framework here, and a GET form
  works without scripting) and keeping the drilldown unfiltered (that is the
  reported bug).

### Decision 5: Terminal snapshot lease (thread 9004)

- `snapshot_payload` uses the existing terminal-aware `lease_held(run)` and
  reports `worker_id: None` when the lease is not held.
- Test: a COMPLETED run's snapshot has `lease.held` false and
  `worker_id` null; a RUNNING run still reports its worker.
- Rejected: clearing `worker_id` in the store on completion (loses the
  audit trail of who ran it).

### Decision 6: Test-auth identity (threads 8618, 8689, 8730)

- `cluster test-auth` mints its ServiceAccount, Role and RoleBinding under
  distinct names (`fabriek-test-auth`, `fabriek-test-auth-role`,
  `fabriek-test-auth-binding`), never `fabriek-worker`: `ensure_rbac()`
  replaces Role `fabriek-worker` in the namespace with the sandbox Role (no
  secrets, no RBAC, no network-policy grants) and the backend's step pods use
  that same service account, so a shared name would strip the test process's
  permissions on the first backend test and a re-mint could not repair it
  (the all-409 path tolerates the existing Role). A test asserts the
  test-auth names never collide with the sandbox names.
- `ROLE_RULES` becomes the full set the in-namespace test process needs:
  pods, pods/exec, pods/log, jobs, PVCs, configmaps, service accounts, roles,
  role bindings and network policies, with the verbs the suite uses
  (create/get/list/watch/update/patch/delete where applicable), plus secrets
  get/create/delete for the secret-provider tests. This Role is minted only by
  the operator-run `cluster test-auth`; the sandbox Role the backend writes
  per run keeps NO secrets grant (business rule from probe 4). The module
  comment claiming this Role mirrors the sandbox Role with no secrets is
  updated to say it is the test-only identity.
- `_ca_data` reads `configuration.ssl_ca_cert` (populated from
  `certificate-authority-data`) or `--ca-data`, and raises a RuntimeError
  naming `--ca-data` when neither exists. The `cert_file` fallback is deleted.
- The create loop catches `kubernetes.utils.FailToCreateError` and treats the
  object as present only when every entry in `api_exceptions` has status 409;
  any other failure re-raises loudly. A second re-mint into an existing
  namespace then succeeds.
- `K8sBackendConfig` gains `manage_namespace: bool = True`. When false,
  `ensure_namespace()` skips the cluster-scoped `read_namespace` call
  entirely (a namespaced Role cannot authorize it) and goes straight to
  `ensure_rbac()`, whose first namespaced write fails loudly if the namespace
  is absent; `ensure_rbac()` still writes the sandbox service account, Role
  and RoleBinding (the minted Role can write those), and `delete_namespace()`
  is a no-op: the operator owns the namespace.
  `_backend_from_run` forwards `overrides["manage_namespace"]` when present,
  so a retention pass over a run whose namespace is shared cannot delete it.
- A `tests/conftest.py` helper `k8s_test_namespace()` returns
  `(FABRIEK_TEST_NAMESPACE, False)` when the variable is set, otherwise
  `(f"fabriek-test-{uuid4().hex[:8]}", True)`. Per-test reconciliation, because
  a namespaced Role cannot create or delete namespaces:
  - `tests/test_k8s_backend.py` and `tests/test_workers.py` pass
    `manage_namespace` from the helper's second element. When it is False they
    skip `delete_namespace` in cleanup entirely (the shared namespace is
    operator-owned); they still delete their own PVC, pods and network policy.
    The `fabriek-worker-` prefix applies only when generating a fresh
    namespace.
  - `tests/test_cluster_secret_provider.py` has no backend, so the helper's
    tuple does not fit. When `FABRIEK_TEST_NAMESPACE` is set it creates its
    secret inside the prepared namespace and deletes only the secret; when
    unset it keeps its current create-and-delete-own-namespace behaviour.
- `dev-cluster-prep-runbook.md` documents setting `FABRIEK_TEST_NAMESPACE` to
  the `cluster test-auth --namespace` value for token-auth runs, and that the
  operator (not a run) deletes the shared namespace when testing is done.
- Tests: CA-only behaviour (no `cert_file` read), all-409 tolerated,
  mixed-409 rejected, and the test-auth names do not collide with the sandbox
  identity. With `manage_namespace=False` a recording fake client shows NO
  `read_namespace` and NO `create_namespace` call while RBAC is still written,
  and `delete_namespace` is a no-op; a shared-namespace
  `cleanup_run_resources` run asserts `delete_namespace` is never called
  (`_backend_from_run` forwards the override). `ROLE_RULES` is asserted a
  verb-for-verb superset of `build_worker_role` (the API server refuses a
  replacement Role that grants more than the caller holds, and the create
  fallback swallows that refusal). The CA and FailToCreateError tests start
  with `pytest.importorskip("kubernetes")` so the dev-only CI job stays green
  without the `[cloud]` extra.
- Rejected: granting namespaces cluster-wide to the minted identity (defeats
  the point of a namespaced token) and widening the sandbox Role (violates
  the FR-6.10 rule that step pods never see secrets).

### Decision 7: Cluster mode honours --dry-run (thread 8067)

- In `_submit_cluster`, the api URL and token requirements move below a new
  early `if args.dry_run:` branch. That branch builds the submissions exactly
  as a real run would and prints one line per entry (slug, pipeline path,
  repo_url, git_ref, git_sha, tenant, owner), then returns 0 with no HTTP.
- Tests: monkeypatch `submit_all` to raise if called and assert exit 0 plus
  the printed lines; a real submission still requires `api_url` and
  `api_token`, and the error names both flags.
- Rejected: keeping the current order and documenting the defect (a dry run
  that mutates is a data-loss hazard).

### Decision 8: Run-state filter validation (thread 8308)

- The `GET /runs` route wraps `RunState(value)` in try/except `ValueError` and
  raises `ApiError(HTTPStatus.BAD_REQUEST, f"unknown run state: {value}")`.
- Test: `?state=unknown` returns 400 with the message, and `?state=RUNNING`
  still filters (the enum values are uppercase).
- Rejected: ignoring the bad value (silently widens the query) and dropping
  the filter feature (used by the viz).

### Decision 9: Worker scale-down safety (thread 5733)

- While a worker holds a run lease, `_lease_keeper` sets
  `controller.kubernetes.io/pod-deletion-cost` on its own pod to a high value
  and clears it to `0` when the lease ends. The pod name comes from
  `FABRIEK_WORKER_ID`; the namespace comes from a new
  `FABRIEK_POD_NAMESPACE` env (fieldRef `metadata.namespace`) in
  `40-workers.yaml`.
- Patch failures log a loud warning and never fail the run. This is an
  advisory scheduling hint; lease fencing and re-adoption remain the
  correctness backstop, so a wrongly deleted worker is recoverable.
- `10-rbac.yaml` gains a namespaced Role `fabriek-worker-pod-cost` in
  `fabriek-system` (pods get/patch) bound to the `fabriek-worker` service
  account.
- The depth-based replica count already never drops below the number of
  non-terminal runs; no change there.
- Tests: the annotate helper sets and clears the value and warns on failure;
  the manifests carry the Role and binding and the env var; a kind test
  (guarded like the other k8s tests) shows a deployed worker carrying the
  annotation while leasing.
- Rejected: scale-to-zero-when-idle logic (an APIServer-side controller is out
  of scope and the annotation is the documented Kubernetes mechanism) and
  per-run pod ownership (workers are shared, not per run).

### Decision 10: Git input validation and checkout hardening (thread 6196)

- Validators live beside `validate_run_id` in `run_store.py`:
  - `repo_url`: must start with `https://`; rejects empty values, leading
    `-`, other schemes and ssh forms. `submit_run` keeps its existing
    non-empty check; this adds the scheme rule and matches
    `authenticated_url`'s clone-time refusal of ssh remotes.
  - `git_ref`: `^[A-Za-z0-9][A-Za-z0-9._/-]*$`, no `..`, length cap 255.
  - `git_sha`: optional, `^[0-9a-f]{40}$` or `^[0-9a-f]{64}$`, validated from
    `overrides["git_sha"]` (it is not a submission body field: `submit.py:183`
    places it there). `clone_workspace` validates it before it reaches git
    and raises a ValueError naming the field.
- `clone_workspace` also runs the `git_ref` validator before checkout
  (defence in depth: the API validates submissions, but the clone path does
  not rely on it), so a ref beginning with `-` is rejected before git is
  invoked.
- `SubmissionApi.submit` calls the `repo_url` and `git_ref` validators and
  raises `ApiError(BAD_REQUEST)` naming the field.
- `git_ops.clone_workspace` runs
  `git checkout --detach --end-of-options <target>`, and `ensure_branch` uses
  the same ordering where it checks out a submitted ref.
- Existing fixtures that POST a non-URL `repo_url` (`"u"`) must become
  `https://` values: `tests/test_cluster_auth.py` `_submit`, the
  `_post(base, "/runs", ...)` bodies in `tests/test_submission_api.py`, and
  `tests/test_workers.py:226`. A test that is not exercising the submission
  path may call `store.submit_run` directly instead.
- Tests: submit returns 400 for each bad repo_url/git_ref input; a ref
  beginning with `-` never reaches git in `clone_workspace` (validator) and
  the checkout argument order keeps any accepted ref positional; an
  overrides `git_sha` that is not 40/64 hex fails loudly before clone; a
  git_ops test proves the argument order.
- Rejected: relying on `--` alone (git's option terminator for checkout is
  `--end-of-options` in the argument position that accepts a revision) and
  normalising bad input silently (the DDD rule: validate at the entry point,
  loud failure for expected bad input).

## Dead code to remove

The dev agent MUST run its own sweep, not only verify the entries below: for
every removed symbol, grep for siblings of the same kind (call sites, error
classification members, tests, docs, qa fixtures and scripts referencing it).
This list is a floor, not the set.

- `src/fabriek/cluster/test_auth.py` `_ca_data`: delete the
  `configuration.cert_file` fallback (lines 135-138). The client certificate
  is never a CA bundle.
- `src/fabriek/viz/cluster_views.py` `render_reporting`: delete the inert
  `<option value="custom">` markup (line 445). `_window` has no `custom`
  branch to remove; confirm this during the edit.

## Assumptions

- Verified: every file, line and behaviour cited in Evidence and Design was
  read at `ea01c80` in the `fanout-unit-6` worktree.
- Verified: the `python:3.12-slim` multi-arch index digest
  `sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016`
  resolved live from the Docker Hub registry API on 2026-12-03.
- Verified: local git 2.54.0 accepts `git checkout --detach --end-of-options`.
- Verified (2026-12-03): the three Decision 6 RBAC constraints were confirmed
  against the Kubernetes RBAC reference ("Privilege escalation prevention and
  bootstrapping": a Role or ClusterRole can only be created or updated by a
  caller who already holds every permission it contains at that scope, or who
  holds the `escalate` verb; a binding only when the caller holds the
  referenced role's permissions, or holds `bind`; namespaced Roles grant
  namespaced resources only) and on kind `fabriek-dev` (v1.36.4) and AKS
  `fabriek-probe` (v1.36.5) by impersonation and direct API calls: a namespaced Role cannot read or create
  the cluster-scoped Namespace (`can-i` no; direct
  `GET /api/v1/namespaces/<ns>` 403 with a real TokenRequest token while the
  pods list is 200), while creating service accounts, Roles and RoleBindings
  in the namespace, pods/exec, pods/log, NetworkPolicy create/update and
  secrets get all succeed. A Role granting a permission the caller does not
  hold (secrets list/watch) is refused with "attempting to grant RBAC
  permissions not currently held"; binding the admin ClusterRole is refused
  the same way; a subset Role and its binding are allowed.
- Unverified: the ReplicaSet controller honours
  `controller.kubernetes.io/pod-deletion-cost` on the pinned AKS and kind
  versions. It is a documented stable Kubernetes feature since 1.22, not
  probed here. The design treats it as advisory (lease re-adoption is the
  backstop) and the Verification plan includes a kind annotation check.
  Accepted for the first slice.
- Unverified: CI's Ubuntu git supports `--end-of-options` (available since
  git 2.24, 2019). The Verification plan runs the git tests in CI.
- Unverified: the engine image runs correctly as uid 1000 against real PVs.
  Verification includes the CI smoke import and a kind apply + API health
  check after the fsGroup change.

## Tests

- `tests/test_engine_image.py` (new): `.dockerignore` env patterns;
  `Dockerfile.engine` base digest, `USER 1000`, chown lines; `fsGroup: 1000`
  present on all four control-plane manifests.
- `tests/test_cli_cluster.py`: `strategy: Recreate` on the API Deployment.
- `tests/test_workers.py`: ApiClient retries a refused connection then
  succeeds; a POST that raises `ConnectionResetError`/`RemoteDisconnected` is
  attempted once and surfaces (never duplicated), while a GET retries;
  reconciliation after a reset on claim/`record_step`/transition treats an
  applied mutation as success and does not duplicate; an exhausted claim retry
  backs off instead of exiting the worker loop; audit path outside the run
  directory fails loudly before the backend config; the report falls back to
  the contained audit path without reading the outside file; deletion-cost
  helper set/clear/warn; namespace helper wiring.
- `tests/test_cluster_views.py`: containment (.., absolute, symlink, another
  run's directory) returns empty data and never reads; reporting form markup
  and filtered drilldown; terminal snapshot lease.
- `tests/test_submission_api.py`: repo_url scheme and git_ref 400s; unknown
  state 400 and valid state filter.
- `tests/test_fanout_cluster.py`: `--cluster --dry-run` prints and does not
  call `submit_all`; real submission still requires api_url and api_token.
- `tests/test_cluster_git_ops.py`: `--end-of-options` ordering; a ref
  beginning with `-` is rejected before git invocation; an overrides
  `git_sha` that is not 40/64 hex fails loudly before clone.
- `tests/test_k8s_backend.py`: `manage_namespace=False` skips namespace
  creation but still writes RBAC.
- `tests/test_cli_cluster.py`, test-auth additions: CA-only (the `cert_file`
  fallback is gone), FailToCreateError all-409 tolerated, mixed-409 rejected,
  Role resource list.
- `tests/test_cluster_secret_provider.py` drops its `ROLE_RULES` no-secrets
  assertion; the sandbox-Role equivalent already lives in
  `tests/test_k8s_backend.py:291-303`, so the expanded test-auth Role does not
  redden the suite.
- `tests/test_cluster_retention.py`: retention client retries the same
  transport errors.
- Existing k8s tests that create namespaces switch to the conftest helper and
  stop deleting a shared prepared namespace.
- `tests/test_repo_ascii.py` remains the whole-repo ASCII gate.

## Verification plan

1. Full non-docker suite on `main`'s `.venv` with
   `PYTHONPATH=src`: `pytest tests/ -m "not docker" -q` green.
2. Docker-marked suite green (local Docker available).
3. `pytest tests/test_repo_ascii.py` green.
4. CI on the PR: `test`, `image-pins` and `engine-image` jobs all pass. The
   engine-image job proves the non-root image still imports the control
   plane.
5. kind check for the pod-deletion-cost annotation: deploy the worker
   Deployment with the kind override and a minted token, claim a run, assert
   the pod carries the annotation while leasing and loses it after; this also
   exercises `FABRIEK_TEST_NAMESPACE` end to end.
6. kind apply of the API with `strategy: Recreate` and `fsGroup: 1000`, then
   `kubectl rollout restart` during an idle period: never more than one API
   pod exists at a time (Recreate has a short zero-pod window), the rollout
   completes, and the SQLite store reopens cleanly (health endpoint answers
   afterwards). Repeat once during a running step: the worker reconciles the
   interrupted mutation and the run completes; it is not marked FAILED for
   the restart.
7. `fabriek cluster apply --engine-image <local tag>` still substitutes the
   placeholder, and `fabriek <pipeline> --cluster --dry-run` prints without
   reaching the network (verified by running it with no API reachable).
8. The two CI fixes found during the parallel investigation landed separately
   on the feature branch; they are not part of this unit's scope.
9. Every Unverified assumption above is either closed by these checks or
   explicitly accepted.

## Out of scope

- The public docs cluster section (docs/cli.md / README) - a docs gap to fill
  once the PR lands.
- Bind defaults (plan 074 keeps and documents 0.0.0.0 for ClusterIP).
- Strict base64 decoding (owned by plan 075; thread resolved).
- The extension guard (owned by 075; thread resolved).
- Auth/TLS/Entra, billing, SaaS substrate.
- The two CI failures found on `ea01c80` during the parallel investigation
  (the dead `ApiException` import in `deploy.py` and the missing skip guard
  in `test_k8s_backend.py:528`). They are fixed separately from this unit on
  the feature branch.
- Merging PR #3 (never without explicit instruction).

## Sequencing

- Runs after plans 074 and 075, both already in `loop/fanout/unit-6`
  (`ea01c80`). No other plan is in flight.
- When 078 is approved, mark plan 076 `SUPERSEDED`: its remaining open
  threads are covered here, and its decisions 3 (bind defaults) and 8 (strict
  base64) are overtaken or resolved elsewhere.
- The plan is consumed by the fabriek loop via the normal path: commit to
  `loop/fanout/unit-6`, then fan out one run per plan doc from the main
  checkout with `--base-ref loop/fanout/unit-6`.
- Everything lands on `loop/fanout/unit-6` and force-pushes
  `origin/unit-6-cloud-native` (PR #3 head) after review.

## Decisions (recorded ready)

1. Engine image: `.dockerignore` env patterns, pinned base digest, uid 1000,
   HOME, chowns, `USER 1000`, and `fsGroup: 1000` on all four control-plane
   manifests; operator deletes root-owned run-store data before the first
   non-root apply.
2. API Deployment is `Recreate`; worker and shared API clients retry transport
   errors with bounded backoff (5 attempts, 0.5s doubling, cap 4s), HTTPError
   excluded.
3. One workspace-containment helper; workers fail loudly on an outside audit
   path; viz reads treat outside paths as absent data with a warning.
4. Reporting window is a GET form (7/30/90, no custom), and the drilldown is
   filtered by the same cutoff as the cards.
5. The run snapshot's lease is terminal-aware.
6. Test-auth mints a namespaced identity with the full test Role; CA comes
   only from `ssl_ca_cert`/`--ca-data`; FailToCreateError is tolerated only
   when every exception is 409; `manage_namespace=False` reuses an
   operator-created namespace while still writing sandbox RBAC.
7. `--cluster --dry-run` prints the submissions and posts nothing.
8. An unknown `state` query value returns 400.
9. A leasing worker marks its own pod with a high pod-deletion-cost and clears
   it on release, via a namespaced pods get/patch Role.
10. `repo_url` (https only) and `git_ref` are validated at submission;
    `overrides["git_sha"]` is validated in `clone_workspace` before it
    reaches git; checkout uses `--end-of-options`.

## Review findings (recorded ready)

Round 1 (two subagents, plan structure/coverage and assumptions/blind spots).
Every finding recorded with its disposition:

- Critical - `workers.py` `_message` does not exist; the function is
  `_default_report` (line 892). Fixed: Evidence now names `_default_report`
  and `_backend_from_run`.
- Important - `git_sha` is not a submission body field; it travels in
  `overrides["git_sha"]` (`submit.py:183`), and `repo_url` already has a
  non-empty check in `submit_run`. Fixed: Evidence, Decision 10, Files and
  Tests now place `git_sha` validation in `git_ops.clone_workspace` on the
  overrides value, and the `repo_url` scheme rule is stated as an addition
  to the existing check.
- Important - `tests/test_image_pins.py` tests the GHCR pin checker and is the
  wrong home for engine-image assertions; the fsGroup bullets contradicted
  each other. Fixed: new `tests/test_engine_image.py` (Create) carries
  dockerignore, Dockerfile and fsGroup assertions; `test_cli_cluster.py`
  carries only the Recreate assertion; `test_image_pins.py` is untouched.
- Important - the namespaced minted token cannot create or delete namespaces,
  so the three namespace-creating tests need per-test reconciliation.
  Fixed: Decision 6 spells out the per-test behaviour (shared
  `FABRIEK_TEST_NAMESPACE` with no `delete_namespace` cleanup when
  `manage_namespace` is False; the secret-provider test creates its secret in
  the prepared namespace and deletes only the secret).
- Important - the cutover instruction put the `cluster/` directory on the
  wrong volume (it lives on the run-data PVC, not the run-store PVC).
  Fixed: Decision 1 names both volumes.
- Minor - `repo_url` accepted `git@` which `authenticated_url` refuses at
  clone. Fixed: https-only, matching the clone path.
- Minor - the `K8sBackendConfig` evidence bullet sat under the `test_auth.py`
  heading. Fixed: the filename is now stated.
- Minor - `step.log_ref` is worker-written behind the worker-only route, so
  "a submitter controls all three fields" overstated the surface.
  Fixed: Evidence distinguishes submitter-controlled `audit_path` from
  defense-in-depth `log_ref` containment.
- Minor - the dead-code sweep named a `_window` "custom" branch that does not
  exist. Fixed: only the `<option value="custom">` markup is listed.
- Minor - the Out-of-scope CI note named the `deploy.py:171` import, which is
  being removed separately. Fixed: the note now says the two CI fixes landed
  outside this unit.

Verified with no issue: the Docker Hub base digest, local
`git checkout --end-of-options` behaviour, `FailToCreateError` semantics in
`kubernetes==36.0.3`, the absence of `fsGroup`/`USER`/Recreate in the current
manifests and Dockerfile, the strategy-field readers, and the three
`overrides["audit_path"]` readers.

Round 2 (confirmation, structure/coverage reviewer). No Critical findings; two
Important findings, both fixed:

- Important - Decision 3 gave `_backend_from_run` a containment fix but left
  `_default_report`'s `audit_path` read (line 892, read at ~901-906) with no
  disposition, although Evidence counts it as the third reader. Fixed:
  Decision 3 now states `_default_report` treats an outside path as absent
  and reads only `run_audit_path(run_id)`, and the `test_workers.py` bullet
  covers the fallback (no read of the outside file).
- Important - `api_client.py` defines no client; it re-exports
  `workers.ApiClient` (line 15) and retention imports from `.workers`
  directly, so the plan's `api_client.py` Modify entry described a change
  that cannot live there. Fixed: the Modify entry is dropped and Decision 2
  names `workers.ApiClient._request` as the single retry point shared by
  workers, retention and the viz re-export.

Verified with no issue: `_default_report`/`_backend_from_run` line anchors,
`submit.py:183` setting `overrides["git_sha"]`, the existing `repo_url`
non-empty check, `_window` having no `custom` branch, the new
`tests/test_engine_image.py` Create target, the dead `cert_file` fallback, the
inert `<option value="custom">` markup, and the out-of-scope CI-fix
references.

Round 2 (confirmation, assumptions/blind-spots reviewer). No Critical; two
Important and two Minor findings:

- Important - the https-only `repo_url` rule breaks existing fixtures that
  POST `repo_url: "u"` (`tests/test_cluster_auth.py` `_submit`,
  `tests/test_submission_api.py` `_post` bodies, `tests/test_workers.py:226`),
  and `tests/test_cluster_auth.py` was not in the Modify list, so the plan's
  own full-suite gate would go red. Fixed: Decision 10 gained the fixture
  migration rule (https values, or a direct `store.submit_run` call where the
  submission path is not under test); `tests/test_cluster_auth.py` joined the
  Modify list and the two sibling entries note the fixture change.
- Important - `_default_report`'s `audit_path` read had no containment
  disposition. Already fixed in the structure confirmation round (Decision 3
  now names the absent fallback); the reviewer read the pre-fix text.
- Minor - the test-auth behaviour tests were pointed at the source module.
  Fixed: they now live in `tests/test_cli_cluster.py`, whose Modify entry
  names the CA, FailToCreateError and Role assertions.
- Minor - Evidence said `submit_run` checks `repo_url` and `git_ref`
  non-empty. Fixed: only `repo_url` is checked; `git_ref` is not checked at
  all.

Round 3 (confirmation pair). The blind-spots reviewer returned 1 Critical and
2 Important; the structure reviewer returned 8 Important (the retry finding
was duplicated). On the user's instruction all ten were folded into this plan
as the final patch, and a further review round (round 4) was requested:

- Critical - `cluster test-auth` defaults its ServiceAccount, Role and
  RoleBinding to `fabriek-worker`, colliding with the sandbox identity that
  `ensure_rbac()` replaces in the same namespace; the test process loses its
  grants on the first backend test and a re-mint cannot repair it (all-409).
  Fixed: distinct `fabriek-test-auth*` names, a no-collision test, and the
  runbook pairing.
- Important - the `_request` retry covered `POST /runs`, so a
  `ConnectionResetError` after the server committed could create a duplicate
  run. Fixed: classified policy (never-sent failures retried for all methods;
  resets retried only for reads), fanout named as the fourth caller, POST
  no-retry test.
- Important - retention cleanup was blocked by the new `_backend_from_run`
  containment failure. Fixed: `strict=False` cleanup mode falls back to
  `run_audit_path(run_id)`; deletion always proceeds.
- Important - `manage_namespace=False` did not gate `delete_namespace()`, so
  retention could delete the operator-owned shared namespace. Fixed: delete
  is a no-op when false, `_backend_from_run` forwards the override, test
  added.
- Important - the `log_ref` fixture in `tests/test_cluster_views.py` sits
  outside the run directory and would break under `run_logs` containment.
  Fixed: fixtures move under `run_workspace_dir(run_id)` with
  `FABRIEK_CLUSTER_WORKSPACES` pointed at the test temp root.
- Important - constructing `FailToCreateError` imports kubernetes, so those
  tests would fail the dev-only CI job. Fixed: `pytest.importorskip`.
- Important - `?state=running` is invalid (uppercase enum). Fixed: the test
  uses `?state=RUNNING`.
- Important - a `-`-leading ref was not rejected before git invocation.
  Fixed: `clone_workspace` runs the `git_ref` validator before checkout.
- Important - Verification item 6 demanded an impossible Recreate invariant
  (exactly one pod throughout). Fixed: never more than one pod at a time,
  health answered after the rollout.
- Important - `tests/test_cluster_retention.py` had a promised test but was
  only in the Read list. Fixed: moved to Modify with its scope.
- Minor - the `cert_file` fallback line range is 135-138. Fixed.

Round 4 (the user-requested extra round; final). The structure reviewer
returned 1 Critical and 2 Important, the blind-spots reviewer 3 Important; all
six were applied as reviewer-prescribed fixes, with no further round:

- Critical - `manage_namespace=False` cannot read the cluster-scoped
  `Namespace` with a namespaced Role, so `ensure_rbac()` would never run and
  every shared-namespace test would 403. Fixed: the flag skips
  `read_namespace` entirely and goes straight to `ensure_rbac()`, whose first
  namespaced write fails loudly if the namespace is absent.
- Important - adding secrets to `ROLE_RULES` reddens
  `tests/test_cluster_secret_provider.py:145-150`, which asserts no secrets.
  Fixed: that assertion moves to `build_worker_role` (already covered in
  `tests/test_k8s_backend.py`), the file is in Modify, and the stale module
  comment is updated.
- Important - the POST/DELETE no-retry property had no test. Fixed: the
  `test_workers.py` bullet now pins a one-attempt POST reset and a retried
  GET.
- Important - a worker mid-step during a Recreate could fail the run or exit
  the loop. Fixed: reconciliation by re-read for mutating calls, a longer
  never-sent backoff (8 attempts, ~20s), `Worker.loop` catching an exhausted
  claim, and a mid-step rollout check in Verification 6.
- Important - the new `manage_namespace`/cleanup/Role-superset behaviours were
  not pinned. Fixed: Decision 6's Tests bullet now asserts no
  `read_namespace`/`create_namespace`, the `delete_namespace` no-op, a
  shared-namespace cleanup that never deletes, and a verb-for-verb
  `ROLE_RULES` superset of `build_worker_role`.
- Important - the D1 cutover deleted root-owned files while the root
  workloads still ran. Fixed: scale the four control-plane workloads to zero,
  delete, then apply the non-root manifests.

Round 5 (user-requested documentation and live-cluster verification,
2026-12-03). No findings; evidence only, recorded in Assumptions. The
Kubernetes RBAC reference and a real kind cluster confirm every Decision 6
mechanism: a namespaced Role cannot touch the cluster-scoped Namespace
(direct API 403 with a real token, pods list 200), namespaced writes
(service accounts, Roles, RoleBindings, pods/exec, pods/log, NetworkPolicy,
secrets get) succeed, and escalation prevention refuses a Role or binding
that would grant permissions the caller does not hold while allowing a
subset Role and its binding. The personal AKS cluster (`fabriek-probe`,
v1.36.5) reproduced every decisive result: a direct GET of the cluster-scoped
Namespace returns 403 and the pods list 200 using a real TokenRequest token;
creating a subset Role and a real step pod is allowed; a Role granting
secrets list/watch is refused; binding the admin ClusterRole is refused.
