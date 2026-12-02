# Plan 076: Cluster hardening and hygiene

**Status:** READY

**Goal:** Close the independent, low-risk gaps from the PR review: build-context leakage, engine image hygiene, bind defaults, viz least privilege, path validation, extension import source, test-auth CA handling, base64 strictness, API rollout strategy, and the remaining viz UX defects.

**Size:** Medium. Small changes across the image, the API, the viz, the test-auth helper, and the manifests.

**Tech stack:** Docker, Python 3.12 stdlib, Kubernetes manifests, pytest.

## Evidence

- `.dockerignore` exists but does not exclude `.env` files; the engine image builds from the repo root (`COPY . /src`), so a local `.env` can enter the image layer.
- `Dockerfile.engine` uses the floating base `python:3.12-slim` and never sets `USER`, so the control plane runs as root.
- `src/fabriek/cluster/api.py:370` defaults `FABRIEK_BIND_HOST` to `0.0.0.0`; `src/fabriek/cluster/viz_server.py` defaults its host the same way, while both manifests set `0.0.0.0` explicitly.
- `src/fabriek/cluster/manifests/50-viz.yaml` runs the viz under `serviceAccountName: fabriek-control-plane`; the viz never calls the Kubernetes API.
- `src/fabriek/viz/cluster_views.py:108-130` reads `overrides["audit_path"]` and `step.log_ref` as filesystem paths without a containment check; the worker writes the audit file and log directory from the same unvalidated values (`workers.py:689`; `k8s_backend.py:881` and `:1086`).
- `src/fabriek/cluster/step_runner.py` loads extensions with `workspace=/workspace` (the pod path) while the clone lives on the worker. The guard `_refuse_workspace_resident_file` (`src/fabriek/engine/registry.py:113-124`) REFUSES extensions that resolve inside the workspace, so the import source must be the installed package and the guard root must be the clone; pointing either at the clone would be rejected.
- `src/fabriek/cluster/test_auth.py:131` uses `configuration.cert_file` as `ca_data`; `kubernetes==36.0.3` exposes `ssl_ca_cert` (set by `load_kube_config` from `certificate-authority-data`) and has no `certificate_authority` attribute. The helper calls `create_from_dict` (`:162`), whose 409s surface as `FailToCreateError` with `api_exceptions`, not `ApiException`. Its namespaced Role (`:19-25`) lacks the grants the loop needs inside the test namespace (`pods/exec`, serviceaccounts, roles, rolebindings, networkpolicies).
- Strict base64 decoding is owned by 075; this plan does not repeat it.
- `src/fabriek/cluster/manifests/30-submission-api.yaml` has `replicas: 1` and no rollout strategy; a RollingUpdate can briefly run two API pods against one SQLite file.
- `src/fabriek/viz/cluster_views.py` drops the viewer on the reporting link by relying on `?viewer=` (074 replaces that with the session cookie), renders a time-window control with no form handler, does not apply the window to drill-down rows, and keeps the worker id label after a run completes.

## Files

**Modify:**
- `.dockerignore` - add `.env`, `.env.*`, `**/.env`, `**/.env.*`, `*.env`, `.envrc`.
- `Dockerfile.engine` - digest-pinned base, non-root user, owned workdir.
- `src/fabriek/cluster/api.py` - bind default `127.0.0.1`.
- `src/fabriek/cluster/viz_server.py` - bind default `127.0.0.1`.
- `src/fabriek/cluster/manifests/50-viz.yaml` - default service account, `automountServiceAccountToken: false`, `securityContext.fsGroup: 1000`.
- `src/fabriek/cluster/manifests/60-retention-cronjob.yaml` - `securityContext.fsGroup: 1000` only; 075 gives retention its dedicated `fabriek-retention` identity and token.
- `src/fabriek/cluster/manifests/30-submission-api.yaml` - `strategy: Recreate`, `securityContext.fsGroup: 1000`.
- `src/fabriek/cluster/manifests/40-workers.yaml` - `securityContext.fsGroup: 1000`.
- `src/fabriek/viz/cluster_views.py` - path containment for audit/log reads, reporting window as a form, window applied to drill-down rows, lease label only while active.
- `src/fabriek/cluster/workers.py` - contain the audit path before writing (`:689`).
- `src/fabriek/cluster/k8s_backend.py` - contain the audit and log paths before writing (`:881`, `:1086`); add `manage_namespace: bool = True` so a pre-created namespace can skip `ensure_namespace` (`:755-770`, cluster-scoped verbs).
- `src/fabriek/cluster/step_runner.py` - pass the clone path to `load_extensions`.
- `src/fabriek/cluster/test_auth.py` - CA from `ssl_ca_cert`, `FailToCreateError` 409 handling, operator-created namespace plus the extended namespaced Role (`pods`, `pods/exec`, `pods/log`, `jobs`, `persistentvolumeclaims`, `configmaps`, `serviceaccounts`, `roles`, `rolebindings`, `networkpolicies` create/get/list/watch/delete plus `networkpolicies` update/patch); the error names the real flag `--ca-data`.
- `tests/test_cluster_views.py` (move its existing audit/log fixture paths under the run directory), `tests/test_cluster_step_runner.py`, `tests/test_cli_cluster.py`, `tests/test_submission_api.py`, `tests/test_image_pins.py`, `tests/test_cluster_retention.py` (retention client retry), `tests/test_workers.py` (worker client retry), `tests/test_k8s_backend.py` (pre-created namespace skip) - new assertions.
- `src/fabriek/cluster/api_client.py` (created by 075, the retention/viz client) and `src/fabriek/cluster/workers.py:152-205` (`workers.ApiClient`, the worker's client) - bounded retry/backoff for connection errors during an API Recreate gap; the worker client is the one that keeps claim/record/get_run/set_branch alive.
- `aidlc-docs/construction/unit-6/code/reporting-and-viz.md`, `code/deployment.md`, `infrastructure-design/deployment-architecture.md` - document the image user, bind defaults, rollout, and the reporting window.

**Read (context only):** `src/fabriek/engine/registry.py`, `src/fabriek/cluster/deploy.py`, `src/fabriek/cluster/manifests/`.

## Design

1. **Build context.** Exclude every `.env` variant from the image context. Rejected: relying on `.gitignore` (Docker does not read it).
2. **Engine image.** Pin the base to its multi-arch index digest (`FROM python:3.12-slim@sha256:<index-digest>`) so the Mac build and the CI build resolve the same platform manifest; record the resolved digest in Review findings; create uid 1000, `chown /src /workspace`, `USER 1000`. `tests/test_image_pins.py` asserts the Dockerfile carries the digest and `USER 1000`, and `.dockerignore` excludes every `.env` variant, because `tools/check_image_pins.py:54-65` scans only `.py/.yaml/.yml` and cannot cover a Dockerfile. Moving off root is a data-cutover change: the probe cluster's existing `runs.sqlite`, WAL/SHM, run directories, audit, and logs were created by root; the operator deletes them before the first non-root apply (explicit delete instruction per the repository rule), and production has no data yet. Verification writes a SQLite row and a file as uid 1000, not just `id -u`. Rejected: root (unnecessary in the control plane and blocks non-root volume writes), distroless (the image needs git and a shell for the control-plane commands), a platform-specific child digest (breaks the other architecture).
3. **Bind defaults.** Both HTTP servers default to `127.0.0.1`; the manifests keep `0.0.0.0` explicitly because the Service must reach the pod. Rejected: keeping `0.0.0.0` as the default (a local run without a manifest is then exposed to the host network).
4. **Viz and retention least privilege (reconciled with 075).** 075 sets the viz to the default ServiceAccount with `automountServiceAccountToken: false`; the viz makes no Kubernetes API calls and reads only the run-data volume. Retention is different: cleanup deletes sandbox namespaces, so 075 gives it a dedicated `fabriek-retention` SA with its token automounted and a ClusterRole for namespaces get/delete; its store-row deletion goes through the HTTP API with its bearer token. This plan asserts that split rather than flattening both to the default account. The API and workers (which write the store and run data) and the viz get `securityContext.fsGroup: 1000` where 075's rewrite does not already set it; the per-run pods already carry that fsGroup (`k8s_backend.py:151-159`).
5. **Path containment per run, read and write.** Resolve audit and log paths against the run's own `run_workspace_dir(run.run_id)`, not the shared `FABRIEK_CLUSTER_WORKSPACES` root: the shared root would let one run point at another run's audit or logs. The viz reads (`cluster_views.py:108-130`) and the worker writes (`workers.py:689`; `k8s_backend.py:881`, `:1086`) use the same per-run root; a path outside it is rejected loudly (404 for a read, a per-run failure for a write). The existing `test_http_per_run_wires_logs_gates_and_readoption` moves its fixture paths under the run directory. Tests cover a path inside the shared root but in another run's directory, plus `..`, absolute paths, and symlinks for both directions.
6. **Extension source, corrected.** Extensions load from the control-plane image's installed package (the same bundled set local mode uses), never from the clone: the guard `_refuse_workspace_resident_file` REFUSES modules that resolve inside the workspace (`registry.py:113-124`), so a clone-resident extension is rejected by design. The fix is the guard root: pass the worker's clone (`workspace=local_root`) so the check compares against the tree the pipeline was loaded from, while `extensions_dir` stays the configured `~/.fabriek/extensions` (`src/fabriek/core/config.py:663`), never the clone. `tests/test_cluster_step_runner.py` pins the clone as the guard root and asserts a non-bundled clone module is refused (a bundled `fabriek.*` ref passes `_is_engine_bundled`, so it cannot be the test case).
7. **Test-auth correctness.** Read the CA from `configuration.ssl_ca_cert` (populated by `load_kube_config` from `certificate-authority-data`) and fail loudly when it is absent; never use `cert_file`. Catch `FailToCreateError` from `create_from_dict` and treat a 409 when every entry in `api_exceptions` has `status == 409`. The helper's error message names `--ca-data`, the real flag. Create the test namespace with the operator's own credentials (the helper already runs host-side with them), then write a namespaced Role that actually covers the loop: `pods` create/get/list/watch/delete, `pods/exec` create, `pods/log` get, `jobs` create/get/list/watch/delete, `persistentvolumeclaims`, `configmaps`, `serviceaccounts`, `roles`, `rolebindings`, `networkpolicies` create/get/list/watch/delete and update/patch. A resource-list test asserts every granted resource, not only verbs, so a dropped grant fails. The minted identity is namespaced and cannot create other namespaces, so the k8s tests that need extra namespaces run with the operator kubeconfig; the stepping-stone path stays inside the operator-created namespace with `manage_namespace=false`, because `read_namespace`/`create_namespace` are cluster-scoped (`k8s_backend.py:755-770`).
8. **Strict secrets.** Owned by 075 (secret-provider work); this plan does not repeat the decode change.
9. **Rollout strategy and the API gap.** API `Recreate` (single SQLite writer); workers and viz keep RollingUpdate. The Recreate gap must not kill workers: the worker's `workers.ApiClient` (`workers.py:152-205`) retries `URLError` and `ConnectionResetError` with bounded backoff (5 attempts, 0.5s doubling, capped at 4s) around `get_run`, `claim`, `record_step`, `transition`, and `set_branch`; `HTTPError` is excluded (it subclasses `URLError` and is already converted at `:169`). The retention/viz client (`cluster/api_client.py`) gets the same policy for its calls. `tests/test_workers.py` simulates a refused connection and asserts the worker survives; `tests/test_cluster_retention.py` does the same for retention.
10. **Viz UX.** The reporting window becomes a GET form with 7/30/90 options (the inert `custom` option is removed); the selected window filters both aggregates and drill-down rows; viewer continuity comes from 074's session cookie (never a re-added query parameter); the `lease-state` span is removed once the run is terminal (there is no worker-id label to change).

## Dead code to remove

None.

## Assumptions

- Verified: the viz makes no Kubernetes API calls (`grep` of `src/fabriek/viz/cluster_views.py` and `viz_server.py`).
- Verified: the API and viz bind defaults are as cited.
- Unverified: the base image index digest - resolved at implementation time and recorded in Review findings.
- Verified: the guard refuses workspace-resident extensions (`registry.py:113-124`), so the clone cannot be the import source; the fix is the guard root.
- Verified: the extension guard is `_refuse_workspace_resident_file` in `src/fabriek/engine/registry.py:113-124` (the `engine/extensions/` package holds only the bundled extensions).

## Tests

- `tests/test_cluster_views.py`: a read path outside the run directory returns 404 (and the existing fixture paths move under it); the window form returns 7/30/90 filtered aggregates and drill-down rows, with no `custom` option; the `lease-state` span is absent for terminal runs.
- `tests/test_cluster_step_runner.py`: the clone is the extension guard root; a non-bundled clone module is refused.
- `tests/test_cli_cluster.py`: the viz manifest omits the service account and disables token automount, while retention keeps `fabriek-retention` with its token (asserting 075's split); the API manifest uses `Recreate`; the control-plane manifests set `fsGroup: 1000`; `_ca_data` prefers `ssl_ca_cert` and fails when absent (the error names `--ca-data`); a `FailToCreateError` whose entries are all 409 is treated as exists; the test-auth Role grants every required resource, including `jobs`, `pods/log`, and `networkpolicies` update/patch.
- `tests/test_submission_api.py`: `_main` defaults `FABRIEK_BIND_HOST` to `127.0.0.1` (monkeypatch `serve_api`); the viz entry point defaults the same.
- `tests/test_image_pins.py`: `Dockerfile.engine` carries a digest-pinned base and `USER 1000`; `.dockerignore` excludes `.env` variants.
- `tests/test_k8s_backend.py` (or `test_cluster_views.py`): a worker audit/log path outside the run's own directory fails loudly, including a path inside the shared root but in another run's directory; `manage_namespace=false` skips `ensure_namespace`.
- Docker build: `docker build -f Dockerfile.engine .` succeeds; the image runs as uid 1000 (`id -u` prints 1000) and can write a SQLite row and a file on a mounted volume.
- `tests/test_cluster_retention.py`: `ApiClient` retries a refused connection and then succeeds within the backoff budget.

## Verification plan

1. The targeted suites, then the full suite (`-m "not docker"` and `-m docker`).
2. Build the engine image and assert the non-root user.
3. Kind deploy: the viz pod has no service account token, retention runs as `fabriek-retention` with its token; the API writes the store PVC; the worker writes run-data (clone, audit, logs) as uid 1000; the API does not mount run-data; the API uses Recreate and workers survive the gap via retry; the path-containment probe returns 404 for reads and the traversal write fails loudly.
4. `python tools/check_image_pins.py` and `tests/test_repo_ascii.py`.
5. Re-read the three amended code/infra docs against the final manifests.

## Out of scope

Auth and SSE (074), execution blockers (075), TLS, Entra, multi-tenant UX.

## Sequencing

After 075. 075 rewrites the same files this plan touches (`50-viz.yaml`, `test_auth.py`, the viz read path) and creates `api_client.py`; 074 owns the cookie and the reporting viewer continuity. Land 076 on top of 075, rebased.

## Decisions (recorded ready)

1. `.dockerignore` excludes every `.env` variant.
2. The engine image is digest-pinned and runs as uid 1000.
3. API and viz default to `127.0.0.1`; manifests set `0.0.0.0`.
4. 075 sets the viz to the default SA with no token and retention to the `fabriek-retention` SA with a token; 076 asserts the split and adds `fsGroup: 1000` where missing.
5. Audit and log paths are contained to the run's own directory for reads and writes.
6. Extensions load from the installed package; the clone is only the guard root; `extensions_dir` stays `~/.fabriek/extensions`.
7. Test-auth uses `ssl_ca_cert`, handles `FailToCreateError` 409s, grants the namespaced loop surface including `jobs`/`pods/log`/networkpolicy updates, and runs with `manage_namespace=false` in a pre-created namespace.
8. Strict base64 is owned by 075, not this plan.
9. The API uses `Recreate`; the worker and retention clients retry connection gaps with bounded backoff.
10. The reporting window is a form and filters drill-down rows.

## Review findings (recorded ready)

### Round 1

- Critical: `configuration.certificate_authority` does not exist in `kubernetes==36.0.3`; the design now reads `ssl_ca_cert` and drops the `cert_file` fallback.
- Important: 409 handling now catches `FailToCreateError` and inspects `api_exceptions`, not `ApiException.status`.
- Important: control-plane PVC ownership was missing; `fsGroup: 1000` is now in the API, workers, viz, and retention manifests, with a kind write check.
- Important: the namespace-grant either/or is resolved: the operator creates the namespace; the minted Role covers pods/exec, serviceaccounts, roles, rolebindings, and networkpolicies.
- Important: decision 6 gains `tests/test_cluster_step_runner.py` and pins `registry.py:113-124` as the guard.
- Important: decision 7 gains a CA and 409 test in `tests/test_cli_cluster.py`.
- Important: the bind test now exercises `_main` (and the viz entry point), not `serve_api`, which already defaults to loopback.
- Important: Dockerfile and `.dockerignore` assertions moved into `tests/test_image_pins.py` because `check_image_pins.py` skips Dockerfiles; the base pin is the multi-arch index digest.
- Important: strict base64 is removed from 076 and left to 075, avoiding a duplicate landing.
- Important: containment now covers the worker write path (`workers.py`, `k8s_backend.py`), not only viz reads.
- Important: the extension-guard assumption now points at `registry.py:113-124`.
- Minor: "no service account" reworded to the default account with no automounted token.
- Minor: one label name, `lease-state`.
- Minor: the reporting-link evidence no longer suggests re-adding `?viewer=`; 074's cookie is the mechanism.
- Minor: retention included in the least-privilege decision.

### Round 2 - assumptions subagent

| ID | Severity | Finding | Disposition |
| --- | --- | --- | --- |
| C1 | Critical | `configuration.certificate_authority` does not exist | Already fixed in Round 1: `ssl_ca_cert`, no `cert_file` fallback |
| C2 | Critical | `create_from_dict` raises `FailToCreateError`, not `ApiException` | Already fixed in Round 1: inspect `api_exceptions` for 409 |
| C3 | Critical | Non-root image would make existing root-owned PVC data unwritable | Decision 2 adds the explicit delete/recreate instruction and a uid-1000 SQLite write check |
| I4 | Important | Containment rooted at the shared run-data root allows cross-run reads | Decision 5 contains to `run_workspace_dir(run.run_id)` |
| I5 | Important | Extension design conflated the import source with the guard root; the guard refuses workspace-resident code | Decision 6 corrected: import from the installed package, clone is the guard root |
| I6 | Important | No test for the test-auth fixes | Round 1 added CA and 409 assertions to `test_cli_cluster.py` |
| I7 | Important | Two proposed tests passed before the change | Bind test already targets `_main`/viz entry; base64 removed with the strict-decode move to 075 |
| I8 | Important | Existing containment test would go red | Decision 5 moves the fixture paths under the run directory |
| I9 | Important | 076 not independent; reporting viewer belongs to 074; strict base64 duplicate | Sequencing now 075-then-076; strict base64 already dropped; viewer continuity marked as 074's cookie |
| I10 | Important | Recreate kills in-flight workers (`URLError` not caught) | Decision 9 adds bounded ApiClient retry/backoff and a test |
| I11 | Important | Test-auth namespace diagnosis wrong: a namespaced token cannot create namespaces | Decision 7 states the k8s tests use the operator kubeconfig; the stepping-stone path stays in the operator-created namespace |
| M12 | Minor | `.dockerignore` misses `<name>.env` / `.envrc` | Patterns added |
| M13 | Minor | `check_image_pins.py` does not inspect Dockerfiles | Already handled in Round 1 via `test_image_pins.py`; index digest retained |
| M14 | Minor | No worker-id label exists | Decision 10 reworded to the `lease-state` span, removed for terminal runs |
| M15 | Minor | The restricted-context rationale does not apply to `fabriek-system` | Decision 2 rationale reworded to unnecessary root and volume writes |
| M16 | Minor | Test-auth error names `--ca-file` | Decision 7 requires `--ca-data` |
| M17 | Minor | The `custom` window option stays inert | Decision 10 removes it (7/30/90 only) |
| M18 | Minor | No docs step | Files and Verification 5 add the three docs |

### Round 3 - confirmation (structure and assumptions)

| ID | Severity | Finding | Disposition |
| --- | --- | --- | --- |
| C1 | Critical | Decisions item 6 still said extensions load from the clone | Decisions item 6 rewritten; `extensions_dir` fixed to `~/.fabriek/extensions` |
| C2 | Critical | Decisions item 5 and the write test still used the shared root | Decisions item 5 rewritten; test covers a cross-run path inside the shared root |
| C3 | Critical | Recreate retry was on the wrong client (`api_client.py`, not `workers.ApiClient`) | Decision 9 and Files now name `workers.ApiClient`; `HTTPError` excluded; `tests/test_workers.py` added |
| C4 | Critical | The minted test-auth Role omitted `jobs`, `pods/log`, and networkpolicy updates | Decision 7 list extended; resource-list test added |
| I5 | Important | Operator-created namespaces still hit cluster-scoped `read_namespace`/`create_namespace` | `manage_namespace: bool = True` added; stepping-stone/test-auth path uses it |
| I6 | Important | The extension test would use a bundled ref that passes the guard | Test now creates a non-bundled clone module |
| I7 | Important | Verification 3 conflated the store and run-data volumes | Verification 3 now asserts API-store and worker-run-data separately |
| I8 | Important | SA removal duplicated 075's manifest rewrite | Decision 4 reframed as verification; Files now assert rather than re-edit |
| I9 | Important | The root-owned data cutover was missing from the docs amendment | Files `code/deployment.md` now carries the delete step |

### Round 3 addendum - cross-plan reconciliation

The 075 confirmation round found retention's namespace cleanup cannot run under the viz's stripped identity. Decision 4, Files, Tests, and Decisions item 4 now reflect the split: viz default SA no token; retention `fabriek-retention` with its token and namespace get/delete. The RWX/RWO split lives in 075 (kind override); this plan asserts manifests only.
