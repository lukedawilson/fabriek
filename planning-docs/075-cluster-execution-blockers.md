# Plan 075: Cluster execution blockers

> **Status: COMPLETED**

**Goal:** Make a cluster run actually execute a consumer pipeline end to end. Fix the secret path, the RBAC grants, run-id validation, deploy idempotency, git clone/commit behaviour, step-runner fidelity, state and lease correctness, and the shared-volume layout that currently blocks multi-node workers.

**Size:** Large. Eight defect clusters across the control plane, the Kubernetes backend, git operations, and the manifests.

**Tech stack:** Python 3.12, `kubernetes==36.0.3` (TS-6.1), SQLite run store, git CLI, Kubernetes manifests, pytest (T1 unit, T2 kind).

## Evidence

**Secrets**
- `src/fabriek/core/config.py` `KNOWN_SECRET_PROVIDERS` is `{"env", "file"}`; the `SecretSpec` validator rejects any other provider, so `from: kubernetes` cannot load (FR-6.10 unreachable).
- `src/fabriek/cluster/secret_provider.py:47-87` resolves refs from one namespace's Secrets; the class reads `read_namespaced_secret(name, self.namespace)` at `:80`, and nothing creates or names the tenant namespace. Tenant secrets live in `fabriek-system`.
- `src/fabriek/cluster/submit.py:74-77` serialises `secrets` as bare step ref names; `src/fabriek/cluster/workers.py:520-528` `_step_env` calls `provider.resolve(names)`, which expects `<secret>/<key>` locators and raises on a bare name.

**RBAC**
- `src/fabriek/cluster/manifests/10-rbac.yaml:13-31` grants namespaces, serviceaccounts, roles, rolebindings, and networkpolicies with create/get/list/watch/delete only: no `update`/`patch` on NetworkPolicies (the backend uses them) and no `pods/exec` (workspace export/import needs it). The ClusterRole has NO secrets rule (probe V9's wide grant was fixed); the remaining secrets grant is the sandbox Role at `k8s_backend.py:408-424`, and `test_auth.py:20-24` mirrors it.
- The same Role cannot create a sandbox Role granting verbs it does not hold (escalation prevention), so provisioning fails unless the ClusterRole carries every verb the sandbox Role needs.
- The `fabriek-system` RoleBinding grants only the autoscale Role (`10-rbac.yaml:53-61`, deployments); no Role allows Secret reads, yet `secret_provider.py:80` reads Secrets there.

**Run identity**
- `src/fabriek/cluster/api.py` submit passes `body.get("run_id")` unvalidated (`api.py:182-183`); `RunStore.submit_run` uses it in `run_workspace_dir`, `clone_workspace`, the audit path, the namespace `fabriek-run-{run_id}`, and URL segments. Traversal and absolute paths reach all of them. The namespace is a DNS-1123 label capped at 63 characters, so the id itself is capped at 51.

**Deploy**
- `src/fabriek/cluster/deploy.py:104` `apply_manifests` uses `kubernetes.utils.create_from_dict` only; a second `fabriek cluster apply` on an existing cluster fails with AlreadyExists.

**Git**
- `src/fabriek/cluster/git_ops.py:49-71`: `commit_all` runs `git commit` with no `GIT_AUTHOR_*`/`GIT_COMMITTER_*`; `clone_workspace` uses `git clone --branch git_ref` (invalid for `HEAD`, the fanout default at `engine/fanout.py:624`); clone does not attach the tenant token; `authenticated_url` returns SSH URLs unchanged (a silent unauthenticated push); `set_remote_url` persists the token in `.git/config`; `_run` error messages embed argv including credentials; `ensure_branch` does not start from an existing remote branch.
- `workers.py:724,730,772` read `github_token_ref`, `teams_webhook_ref`, and `git_token_ref` from run overrides; `submit.py:130-137` and `fanout.py:604-609` never set them.

**Step runner**
- `src/fabriek/cluster/step_runner.py:111-135,156` runs every step with an empty `_initial_state`, so artifacts and verdicts never flow between steps (the brief digest never reaches dev). `LoopState` lives at `engine/graph.py:54`.
- `for_run` accepts secrets (`step_runner.py:84,107`), but the worker call at `workers.py:542` omits them.
- One `build_llm(cfg.llm)` is used, so per-step `llm` profiles are ignored.
- `serialize_step` drops `timeout` and `on_unverifiable`, copies `None` env values, and always splits commands with `split_command`; local execution uses `needs_shell`/`host_shell_execution` for `&&` (`engine/stages.py:391-410`), so the pipeline's deps command breaks in pods.
- `workers._evaluate` maps `unverifiable` to failure, unlike the local router (`stages.py:1258-1263`); a retry that jumps to an already-passed step skips it.
- `k8s_backend.py:173-187` passes memory and CPU strings straight into pod resources; a Docker-style `4g` is not a Kubernetes quantity.

**State and lease**
- `RunStore.transition` has no terminal-state guard; `CANCELLED` can move to `SYNC_BACK`. Cancel and failure transitions (`run_store.py:428-429`, `api.py:231-234`, `workers.py:331-334`) must stay allowed.
- Claims are select-then-update with a process-local lock and no fencing token; a delayed worker can overwrite a newer owner.
- Re-adoption re-exports the clone over the existing PVC, discarding step edits.

**Storage**
- `src/fabriek/cluster/manifests/20-run-store-pvc.yaml` is a `ReadWriteOnce` claim mounted by API, workers, viz, and retention. Multi-node worker autoscaling cannot mount it. The CLI `fabriek cluster viz --store` (`cluster/cli.py:45-50`) and `viz_server.py:11-13` both require the store.

**Retention**
- `retention.py:76-90` deletes only store rows through `ApiClient`; `cleanup_run_resources` (`workers.py:788-809`) deletes workspace, audit, and logs, but the retention CronJob has no run-data mount, so run data leaks once cleanup is not supplied by a worker.

## Files

**Create:**
- `src/fabriek/cluster/api_client.py` - HTTP client used by the viz, retention, and workers (token-aware; `clear_steps`).
- `src/fabriek/engine/fanout.py` - `--git-author-name/--git-author-email`; resolve the base ref to a SHA; populate `overrides` (git SHA, tenant refs, docs).
- `src/fabriek/cluster/manifests/25-run-data-pvc.yaml` - `ReadWriteMany` run-data volume (clones, workspace exports, audit, logs).
- `tests/test_cluster_storage.py` - manifest assertions for the store/data split and single-writer store.

**Modify:**
- `src/fabriek/core/config.py` - allow the `kubernetes` provider.
- `src/fabriek/engine/secrets.py` - register the cluster provider in cluster mode.
- `src/fabriek/cluster/secret_provider.py` - tenant namespace, strict base64, locator errors.
- `src/fabriek/cluster/submit.py` - carry secret locators, docs, invocation, timeout, `on_unverifiable`, filtered env, shell flag, git/GitHub/Teams secret refs, git author.
- `src/fabriek/cluster/workers.py` - resolve secrets from the pipeline config, pass docs/secrets/state, heartbeat during steps, fencing, retry semantics, no re-export on re-adoption.
- `src/fabriek/cluster/step_runner.py` - persistent `LoopState`, docs, per-step LLM profiles, workspace paths, on_unverifiable.
- `src/fabriek/cluster/k8s_backend.py` - shell-aware commands, timeouts, `pods/exec`, NetworkPolicy update, resource quantity translation.
- `src/fabriek/cluster/git_ops.py` - commit identity, clone/checkout, `--` separators, token handling, redaction, branch base.
- `src/fabriek/cluster/deploy.py:104` - create-or-replace.
- `src/fabriek/cluster/run_store.py` - run-id validation, transition table, fencing tokens, cleanup metadata.
- `src/fabriek/cluster/api.py` - reject invalid run ids; token-scoped reads (074); `POST /runs/{id}/steps/clear`.
- `src/fabriek/cluster/retention.py` - token, run-data cleanup through the new mount, keep cleanup-before-delete ordering; runs as `fabriek-retention` with namespace get/delete.
- `src/fabriek/cluster/viz_server.py`, `src/fabriek/cluster/cli.py` - keep the store for local viz; the deployed viz switches to `api_client`.
- `src/fabriek/viz/cluster_views.py` - read through `api_client`; logs from the run-data volume (read-only).
- `src/fabriek/cluster/manifests/10-rbac.yaml`, `20-run-store-pvc.yaml`, `25-run-data-pvc.yaml`, `30-submission-api.yaml`, `40-workers.yaml`, `50-viz.yaml`, `60-retention-cronjob.yaml` - grants (role/rolebinding update, jobs, pods/log, exec, networkpolicy update), `deployments/scale` for the API, 40-workers binds `fabriek-worker`, volume split, API-only store, retention run-data mount.
- `aidlc-docs/construction/unit-6/functional-design/business-logic-model.md` (volume split and secret resolution), `business-rules.md` (RBAC identity split), `infrastructure-design/infrastructure-design.md` (ID-3, ID-4), `infrastructure-design/deployment-architecture.md` (bootstrap and volumes), `aidlc-docs/construction/unit-6/code/control-plane.md`, `code/deployment.md` (service accounts, token refs), `code/reporting-and-viz.md` (viz reads through the API plus the read-only run-data mount).
- `tests/test_run_store.py`, `tests/test_submission_api.py`, `tests/test_workers.py`, `tests/test_k8s_backend.py`, `tests/test_cli_cluster.py`, `tests/test_fanout_cluster.py`, `tests/test_cluster_git_ops.py`, `tests/test_cluster_secret_provider.py`, `tests/test_cluster_step_runner.py`, `tests/test_cluster_views.py`, `tests/test_cluster_retention.py`, `src/fabriek/cluster/test_auth.py` - new behaviour (extend the existing modules; do not add duplicate suites).

**Read (context only):** `src/fabriek/engine/stages.py`, `src/fabriek/engine/proc.py`, `src/fabriek/engine/isolation.py`, `src/fabriek/core/profiles/`, `src/fabriek/engine/graph.py`.

## Design

1. **Secrets resolve through the pipeline's own specs, and the locator never becomes an env-var name.** `SecretSpec` accepts `from: kubernetes`; the spec's `name` stays the step environment variable (the pipeline's existing ref names), while the provider locator is `<secret-name>/<data-key>`. The worker loads the run's pipeline config from its clone, maps each step ref to its `SecretSpec`, and resolves through the env/file/kubernetes providers at step execution; the resolved map is keyed by the spec name. Missing values fail the step loudly. Rejected: using the locator as the env name (invalid characters), copying tenant Secrets into every sandbox namespace, resolving bare names (loses the locator).
2. **Split the grants by identity, and make the manifests use them.** The workers Deployment runs as `fabriek-worker` (40-workers.yaml switches from `fabriek-control-plane`), which carries a provisioning ClusterRole: namespaces get/create, serviceaccounts, roles/rolebindings get/list/create/update (replace needs update), pods/jobs/PVCs/configmaps get/list/watch/create/delete, `pods/exec` create, `pods/log` get, and networkpolicies create/get/list/watch/update/patch, and NO secrets. A `fabriek-system` Role `fabriek-secrets-read` binds Secret get/list to `fabriek-worker`. The API runs as `fabriek-control-plane` with a Role allowing `deployments` and `deployments/scale` get/patch in `fabriek-system` (autoscale); the viz runs as the default ServiceAccount with `automountServiceAccountToken: false`; retention runs as a dedicated `fabriek-retention` SA with its token automounted and a ClusterRole for namespaces get/delete, because cleanup deletes sandbox namespaces. The sandbox Role grants pods/jobs/PVCs/configmaps/logs/exec and NO secrets; `ensure_rbac` reconciles (replaces) that Role every time, so re-adopted namespaces lose the old secrets grant. `test_auth.py`'s ROLE_RULES mirrors the sandbox Role (no secrets, exec present). The FD rule 'the worker holds no cluster-scoped grants' is amended: the worker is the only cluster-scoped workload identity, it holds no cluster-wide Secret read, and cluster-wide `pods/exec` is the deliberate cost of exporting and importing sandbox workspaces. Rejected: one identity for every control-plane pod (gives the API and viz exec), cluster-wide secrets (probe V9), per-run ClusterRoles.
3. **Validate run ids at the API boundary only.** Pattern `^(?=.{1,51}$)[a-z0-9]+(?:-[a-z0-9]+)*$`: 1-51 characters, no leading/trailing hyphen, DNS-1123 label after the `fabriek-run-` prefix. `submit` returns 400; no CLI half (the CLI never supplies a run id). Tests cover `..`, `/`, absolute paths, 52 characters, and a trailing hyphen.
4. **Make apply idempotent without breaking immutable fields.** Create each document; on 409 fetch the existing object and replace it carrying its `resourceVersion`. Services copy the assigned `clusterIP` into the replacement; PVCs are create-only (their spec is immutable) and an existing claim is left untouched at its current size; a requested size change fails loudly with the delete instruction. Rejected: `kubectl` subprocesses (no binary in the engine image), server-side apply (replace covers the two immutable cases; revisit only if a new object type rejects replace).
5. **Fix the git path and give it an identity.** Set `GIT_AUTHOR_NAME/EMAIL` and `GIT_COMMITTER_NAME/EMAIL` from `FABRIEK_GIT_AUTHOR_NAME/EMAIL` (CLI flags `--git-author-name/--git-author-email`; absent values fail the submission loudly). Resolve the submitted ref to a commit SHA at submission time and send the SHA (`HEAD` never reaches the worker); clone without `--branch`, check out the SHA; use `--` before refs and paths; reject SSH remotes loudly; authenticate HTTPS clones and pushes with the tenant token from `git_token_ref` and restore the clean remote URL after pushing; redact credentials from every error. Sync-back checks out `origin/<branch>` when it exists (otherwise creates the branch at the base SHA) BEFORE importing the workspace from the PVC, then imports, commits, and pushes. The submission carries `git_sha`, `git_token_ref`, `github_token_ref`, and `teams_webhook_ref` inside `overrides`, which `api.submit` forwards verbatim (`api.py:70-79`); top-level payload fields are dropped. `src/fabriek/engine/fanout.py` owns the author flags and resolves the base ref to the SHA; `build_submissions` fails loudly when a required ref is absent. After the push, the worker records the pushed commit on the run (`Run.commit_sha`), and the run detail/JSON payloads expose it. Rejected: deriving the author from the tenant id (no such config), checking out after import (discards or overwrites the run's edits).
6. **Carry the graph state and the document inputs.** `EngineStepRunner` persists a `LoopState` (artifacts, `step_verdicts`, `verified_state`) in the run workspace between steps. The submission carries repo-relative `doc_paths`, `aidlc_unit`, and `subject`; the worker reconstructs the loader arguments against its clone (re-rooting any absolute path under the clone) and calls the same `resolve_docs`. Per-step LLM profiles build their own LLM. Command steps run with shell semantics when the command contains metacharacters, carry the step timeout, drop `None` env values, and translate Docker memory quantities (`4g` to `4Gi`). `unverifiable` follows `on_unverifiable` when set, else advances like `pass`. A retry calls the API `POST /runs/{id}/steps/clear` (an `ApiClient.clear_steps` method; the worker holds no store), which removes the target and every later PASSED row, prunes those names from the in-memory `passed` set, and drops their artifacts from the persisted `LoopState`; re-adoption applies the same reset before resuming. The AIDLC loader's `docs_dir` is relative (`aidlc-docs`) while the worker's CWD is the image's `/workspace`, so the worker rebuilds the loader against the clone (`docs_dir=local_root / "aidlc-docs"`), not only `doc_paths`. While a command step runs, the worker streams the pod's output into the run's log file on the run-data volume (`backend.stream_logs`) and records `log_ref` when the pod starts, so 074's SSE feed reads a growing file; the step verdict still comes from the terminal result. Rejected: re-running the whole pipeline per attempt, one LLM for every step, relying on the in-memory passed set.
7. **Guard transitions, fence leases, and migrate the store in place.** A transition table rejects moves out of terminal states and skips states; cancel and failure transitions stay allowed. `claim` returns a fencing token stored on the run; every non-terminal heartbeat, step record, and transition presents it and a stale token is 409. Only the API cancel route is exempt; a worker failure transition presents the token too, so a stale worker cannot mark a re-adopted run FAILED. `RunStore._init_schema` migrates an existing v1 database in place: `PRAGMA table_info(runs)` then `ALTER TABLE runs ADD COLUMN fencing_token TEXT`, the lease epoch column, and `commit_sha TEXT` only when missing; a test opens a v1 database and asserts the columns appear, so no existing `runs.sqlite` fails with `no such column`. Re-adoption keeps the existing PVC and does not re-export the clone. Rejected: optimistic locking by state alone, delete-and-recreate of the store (loses runs).
8. **Split the volumes, state the cutover, and place cleanup.** `fabriek-run-store` stays a 5Gi RWO claim mounted only by the API. `fabriek-run-data` is ReadWriteMany for clones, workspace exports, audit JSONL, and logs: workers mount it read-write, the viz read-only, retention read-write so it can delete a run's directory before deleting the store row through the API. The API does not mount run-data. The PVC carries `__RUN_DATA_ACCESS_MODE__`; the kind run applies `--run-data-access-mode ReadWriteOnce` (local-path is RWO on one node), while production renders ReadWriteMany (Azure Files). Retention runs as the `fabriek-retention` SA with its token and namespace get/delete; its DELETE /runs/{id} removes store rows only and the directory deletion happens first. The split is a fresh-install layout: the probe cluster has no production data, and the operator deletes `/var/lib/fabriek/cluster` and `runs.sqlite` from the old claim before the first apply (recorded in the verification plan; the repo rule requires an explicit delete instruction). Retention's DELETE /runs/{id} removes store rows only; the directory deletion is the retention mount's job and happens first. Rejected: one RWX volume for SQLite (locking is unsafe over network filesystems), pinning every pod to one node (defeats the 20-30 run target).

## Dead code to remove

No symbol is removed. The dev agent MUST sweep for the replaced shapes: grep for `secrets` in `build_worker_role` and `ROLE_RULES`, `--branch`, `split_command` in cluster code, `lease_held` usage that assumes the run row, and `INSERT OR REPLACE` in the run store; update every hit this unit changes. This list is a floor, not the set.

## Assumptions

- Verified: `api.py` uses `ThreadingHTTPServer`; the run store is SQLite with a single writer; the manifests are plain YAML.
- Verified: the pipeline's deps command uses `&&`, so shell semantics are required (`fabriek/pipeline.yaml`).
- Verified: `kubernetes==36.0.3` raises `FailToCreateError` with `api_exceptions`; a 409 on an existing object is detectable from the wrapped `ApiException` status.
- Unverified: the employer AKS cluster offers a ReadWriteMany Azure Files storage class - resolved in the deployment smoke; if absent, the fallback is a single-node control plane recorded as a deviation.
- Verified: kind's default local-path provisioner is ReadWriteOnce, not ReadWriteMany - `kind` docs, local-path-provisioner README. The kind smoke runs on one node, where a RWO claim binds pods across namespaces, so the split is exercised without RWX. The RWX requirement is production-only and asserted at manifest level.

## Tests

- `tests/test_cluster_secret_provider.py`: a kind Secret resolves through `from: kubernetes`; the locator is never used as an env-var name (the spec name is); a bare ref fails with a locator error; a missing key fails loudly; strict base64 rejects garbage; the sandbox Role no longer grants secrets.
- `tests/test_cluster_git_ops.py`: commit uses the configured author; clone checks out a commit and a branch; an existing remote branch is reused; a token URL is redacted from errors; an SSH remote is rejected; a push lands on a local bare repo; `HEAD` resolves to the default branch.
- `tests/test_run_store.py`: terminal states are immutable; cancel and failure still transition; a stale fencing token raises `StoreError`; a v1 database migrates to the fencing columns and `commit_sha`.
- `tests/test_submission_api.py`: a stale fencing token returns 409; an unauthenticated or invalid token returns 401 (074's contract); invalid run ids return 400 (52 characters, a trailing hyphen); `POST /runs/{id}/steps/clear` clears the target and later steps.
- `tests/test_fanout_cluster.py`: `build_submissions` carries `git_sha` and the three refs inside `overrides`; a missing author fails loudly.
- `tests/test_workers.py`: docs and invocation reach the step runner; secrets are resolved and passed; a heartbeat continues during a long step; retry re-runs the target and later steps and clears their PASSED rows; unverifiable follows `on_unverifiable`; re-adoption keeps the PVC; pod output reaches the run log file while the step runs.
- `tests/test_cluster_step_runner.py`: artifacts and verdicts persist across steps; per-step LLM profiles; timeout reaches the pod; state survives re-adoption; a retry drops later artifacts; docs resolve from the clone.
- `tests/test_k8s_backend.py`: shell command with `&&`; timeout carried; `pods/exec` used for export/import; NetworkPolicy update path; `4g` becomes `4Gi`; `stream_logs` yields chunks while the pod runs.
- `tests/test_cli_cluster.py`: RBAC grants contain no cluster-wide secrets; the secrets-read Role exists in `fabriek-system`; manifests mount the split volumes; deploy twice succeeds on kind; 40-workers binds `fabriek-worker`; the API Role has `deployments/scale`; retention binds `fabriek-retention`.
- `tests/test_cluster_storage.py`: store PVC is RWO and mounted only by the API; run-data PVC is RWX, workers read-write, viz read-only, retention read-write; kind uses a single node so the RWO store binds there.
- `tests/test_cluster_retention.py`: retention deletes the run directory through its mount and then the store row through the API; a missing token fails fast; cleanup deletes the sandbox namespace through `fabriek-retention`.

## Verification plan

0. Cutover on an existing cluster: delete `runs.sqlite` (with `-wal`/`-shm`) and `/var/lib/fabriek/cluster` before the first apply; production has no data, and the repo rule requires the explicit delete.
1. Unit suites above, then the full suite without the docker marker.
2. Kind (T2, one node): apply `--run-data-access-mode ReadWriteOnce`, deploy twice, create a run, watch it clone, execute a command step with `&&`, resolve a Kubernetes secret, commit to a local bare repo, confirm the store is API-only and run-data is shared by workers, viz, and retention.
3. Real AKS (T3, operator): apply, submit a run, confirm the workspace export, step logs, commit, PR path.
4. `python tools/check_image_pins.py` and `tests/test_repo_ascii.py`.
5. Amend the FD and infra docs and re-read them against the final manifests.

## Out of scope

Auth and the SSE view (074), hardening items (076), per-tenant secret provisioning UI, SSO, multi-carrier git providers. Live pod-log tailing is IN scope here: the worker writes pod output to the run log file and 074's SSE reads it.

## Sequencing

After 074 (the Authorization contract). 075 rewires the viz to `api_client`, which sends 074's token and relies on 074's owner/tenant checks; 074's SSE feed runs on the view-data interface so this is a source swap, not a transport change. 076 runs after 075: both touch `src/fabriek/cluster/test_auth.py` and `manifests/50-viz.yaml`.

## Decisions (recorded ready)

1. `from: kubernetes` is a valid `SecretSpec`; locator `<secret>/<key>`; tenant namespace `fabriek-system`; resolved maps passed to `for_run`.
2. Identities: `fabriek-worker` (workers; provisioning ClusterRole with role/rolebinding update, jobs, pods/log, exec, networkpolicy update; no secrets; 40-workers binds it), `fabriek-control-plane` (API; deployments and deployments/scale only), `fabriek-retention` (namespace get/delete plus an API token), viz (default SA, no token). A `fabriek-system` secrets-read Role binds to `fabriek-worker`. The sandbox Role grants no secrets.
3. Run ids validated at the API only: 1-51 chars, DNS-1123 label after `fabriek-run-`; 400 otherwise.
4. `fabriek cluster apply` is create-or-replace; re-applying is safe.
5. Git operations set the commit identity, clone then checkout, authenticate only over HTTPS, redact credentials, start from `origin/<branch>` when present, receive their tenant refs from the submission payload, and record the pushed `commit_sha` on the run.
6. The step runner carries `LoopState`, docs, secrets, timeouts, shell semantics, resource quantities, and per-step LLMs; retries reset the target and later steps; `unverifiable` follows `on_unverifiable`; the worker streams pod output into the run log file.
7. Transitions are guarded by a table; non-terminal writes carry a fencing token; re-adoption keeps the PVC.
8. The run store is a single-writer RWO volume mounted only by the API; run data is RWX; viz reads through the API; retention removes the run directory through its run-data mount, then the store row through the API.

## Review findings (recorded ready)

Round 1 (one structure subagent; the assumptions subagent had not returned when this round was applied).

| ID | Severity | Finding | Disposition |
| --- | --- | --- | --- |
| C1 | Critical | RBAC evidence claimed a cluster-wide secrets grant the code does not have | Evidence corrected; the real gaps are pods/exec, NP update/patch, and the missing fabriek-system secrets Role |
| I2 | Important | Sandbox Role secrets grant and test_auth mirror were outside the change surface | Decision 2 names the removal and adds test_auth.py to Files |
| I3 | Important | No fabriek-system Role for Secret reads; RoleBinding had no Role | Decision 2 adds `fabriek-secrets-read` + RoleBinding |
| I4 | Important | `on_unverifiable` dropped in serialisation | Decision 6 carries it; tests updated |
| I5 | Important | CLI run-id validation had no caller; 63-char id breaks the namespace | Decision 3: API-only, 51-char cap, corrected regex |
| I6 | Important | Fencing rule conflicted with cancel/failure transitions | Decision 7: terminal writes exempt; transition table states allowed moves |
| I7 | Important | Viz entry points (`viz_server.py`, `cluster/cli.py --store`) omitted | Files include both; store stays for local viz |
| I8 | Important | Retention could not delete run data through the API | Decision 8: retention gets a run-data mount and deletes the directory before the row |
| I9 | Important | Git/GitHub/Teams token refs never populated | Decision 5: submission payload carries the refs; CLI populates them |
| I10 | Important | Existing test modules omitted and two duplicate suites planned | Files use the existing suites; no duplicate test files |
| I11 | Important | State persistence, per-step LLM, timeout, retry-clear untested | Tests section adds each assertion |
| M12 | Minor | Wrong line refs (deploy.py, fanout.py, step_runner.py) | Corrected |
| M13 | Minor | `RunState` misnamed for the graph state | Corrected to `LoopState` (`engine/graph.py:54`) |
| M14 | Minor | `for_run` does accept secrets; only the worker call omits them | Wording corrected |
| M15 | Minor | Duplicate test placement | Tests consolidated into existing modules |
| M16 | Minor | Strict base64 claimed by both 075 and 076 | 075 owns it; 076 already dropped it |

### Round 2 - assumptions subagent (reviewed the pre-rewrite text)

| ID | Severity | Finding | Disposition |
| --- | --- | --- | --- |
| C1 | Critical | Commit identity source did not exist ("tenant config") | Decision 5 defines `FABRIEK_GIT_AUTHOR_NAME/EMAIL` plus CLI flags and a loud failure; tests updated |
| C2 | Critical | Fencing column added with no migration; existing DB would fail | Decision 7 adds the PRAGMA/ALTER TABLE in-place migration and a v1-DB test |
| C3 | Critical | Volume split stranded existing clones/audit/logs | Decision 8 states the fresh-install cutover and the operator delete instruction |
| C4 | Critical | Locator used as a Kubernetes env-var name | Decision 1 separates the spec name (env) from the locator; test added |
| C5 | Critical | Cluster-wide secrets claim contradicted the code | Already corrected in Round 1 evidence; no code change |
| I1 | Important | Git/GitHub token refs had no producer | Decision 5 names `git_sha` and the three ref fields populated by `build_submissions` |
| I2 | Important | RBAC enumeration incomplete; existing sandbox Roles never updated | Decision 2 lists every verb and makes `ensure_rbac` reconcile (replace) the Role |
| I3 | Important | One identity would get cluster-wide `pods/exec` | Decision 2 splits `fabriek-worker` from `fabriek-api`, viz, and retention |
| I4 | Important | Run-id regex over-permissive | Already fixed in Round 1 (1-51 chars, no trailing hyphen) |
| I5 | Important | Retry reset lived only in memory | Decision 6 adds `clear_steps_from` and drops the LoopState artifacts |
| I6 | Important | Docs resolution had no worker input | Decision 6 adds `doc_paths`, `aidlc_unit`, `subject`, and clone re-rooting |
| I7 | Important | Retention cleanup and run-data access underspecified | Decision 8: viz reads via its mount; retention deletes the directory then the row; the API does not mount run-data |
| I8 | Important | Viz-behind-API needs 074's token and owner checks | Sequencing records the dependency; `api_client.py` forwards the token; 074 owns the checks |
| I9 | Important | Stepping-stone role not updated for exec and no-secrets | Decision 2 requires `ROLE_RULES` to mirror the sandbox Role; `test_auth.py` is in Files |
| I10 | Important | Existing tests pin old behaviour | Already in Files (Round 1); the test list names each module |
| I11 | Important | Viz entry points omitted | Already in Files (Round 1) |
| I12 | Important | Kind cannot bind an RWX claim | Assumptions corrected: kind is RWO on one node; RWX is production-only |
| I13 | Important | Branch base checked out after import could discard edits | Decision 5 orders checkout-before-import |
| I14 | Important | `HEAD` reached the worker unresolved | Decision 5 resolves the SHA at submission |
| I15 | Important | Create-or-replace and immutable Service/PVC fields | Decision 4 preserves `clusterIP`, keeps PVCs create-only, fails loudly on size change |
| I16 | Important | 076 not independent | Sequencing: 076 after 075 (shared `test_auth.py`, `50-viz.yaml`) |
| I17 | Important | Docs list left populated docs stale | Files adds `code/deployment.md`, `code/reporting-and-viz.md`, `deployment-architecture.md` |
| M1 | Minor | `RunState` used for the graph state | Already corrected to `LoopState` in Round 1 |
| M2 | Minor | 409/re-adoption tests in the wrong suites | Tests moved to `test_submission_api.py` / `test_workers.py` |
| M3 | Minor | CLI run-id validation had no input | Already fixed in Round 1 (API-only) |
| M4 | Minor | Line references drifted | Already corrected in Round 1 |
| M5 | Minor | Duplicate test suites planned | Already fixed in Round 1 |
| M6 | Minor | Retention evidence implied a store read | Evidence already accurate; Decision 8 states the mount-based cleanup |

### Cross-plan confirmation (after 074's round 3)

074 assigns this plan two producers it previously lacked: the live pod-log stream (Decision 6, `backend.stream_logs` into the run log file) and `Run.commit_sha` (Decision 5 and the migration). Both are now recorded here; the 074 SSE feed reads their output and adds no cluster access to the viz.

### Round 3 - confirmation (final patch)

| ID | Severity | Finding | Disposition |
| --- | --- | --- | --- |
| C1 | Critical | Worker grant could not create the sandbox Role; identity not bound; API scale missing | Decision 2 rewritten; 40-workers binds `fabriek-worker`; update/jobs/log/exec/networkpolicy verbs; API `deployments/scale` |
| C2 | Critical | Retention namespace cleanup needs the identity the plan stripped | Retention keeps a dedicated `fabriek-retention` SA with its token and namespace get/delete |
| C3 | Critical | RWX run-data cannot bind on kind's RWO local-path | `__RUN_DATA_ACCESS_MODE__` plus `--run-data-access-mode`; kind uses RWO |
| C4 | Critical | Retry reset unreachable from a store-less worker; passed set not pruned | `POST /runs/{id}/steps/clear` through `ApiClient.clear_steps`; prune the in-memory set |
| I5 | Important | Git author/SHA fields were top-level and dropped by `api.submit` | Carried in `overrides`; `engine/fanout.py` added to Files |
| I6 | Important | Terminal-write exemption let a stale worker mark FAILED | Only API cancel is exempt; failure transitions present the token |
| I7 | Important | Cutover delete missing from Verification | Verification step 0 |
| I8 | Important | AIDLC loader's relative `docs_dir` ignores `doc_paths` | Loader rebuilt with the clone as `docs_dir` |
| I9 | Important | `tests/test_auth.py` does not exist; run-id test misplaced | Files point at `src/fabriek/cluster/test_auth.py`; run-id test in `test_submission_api` |
