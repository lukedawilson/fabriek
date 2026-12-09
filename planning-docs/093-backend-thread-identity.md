# Backend run identity from checkpoint thread ID - Plan

> **Status: COMPLETED**

**Goal:** Make the checkpoint thread ID the single run identity passed to the backend, so fresh runs, `--resume`, the Run aggregate, the checkpoint, and the production backend path (the built-in Docker backend and external plugins) agree on one identity. The Docker backend uses the stable identity for labels and registry correlation, and a per-session resource identity for lifecycle names, so repeated opens cannot collide with or delete a live session's resources.

**Size:** Medium. One engine module, the built-in Docker run-id threading and per-session resource naming, contract and docs wording, and their tests. No new service, credential path, migration, or public type.

**Tech stack:** Python 3.12, `src/fabriek/engine/graph.py`, `src/fabriek/backends/docker/`, LangGraph `SqliteSaver`, `fabriek.plugin`, pytest.

## Evidence

`src/fabriek/engine/graph.py` currently creates two different run identities for one run:

- `run_pipeline` opens the backend at `graph.py:334-339` with `BackendOpenRequest(run_id=uuid.uuid4().hex, ...)`, before `_run_pipeline` is called at line 350.
- `_run_pipeline` computes `resume = getattr(args, "resume", None)` and `thread_id = resume or uuid.uuid4().hex` at `graph.py:393-394`.
- `Run.start(..., run_id=thread_id)` is at `graph.py:405`; the `SqliteSaver` uses the same thread ID at `graph.py:428`; a resume with no checkpoint raises at `graph.py:431`.

So the backend session and the Run aggregate and checkpoint use different run IDs. A resumed run opens the backend under a fresh UUID, not the supplied thread ID. The unit-15 plugin ledger, resource labels, and run lease (future work, not present in `src/fabriek` on main) therefore cannot reliably match the checkpoint or adopt the previous attempt.

The built-in Docker backend has the same split. `DockerBackend.__init__` sets `self._run_id = uuid.uuid4().hex` at `src/fabriek/backends/docker/backend.py:591`. That id names the network, proxy containers, exec and provision containers, the egress event file, and the `fabriek.run` labels at `backend.py:191-209`, `:376-386`, `:389-423` (label at `:422`), `:468-490` (label at `:490`), and `:739`. The provider receives the open request but forwards only `pipeline_path`, `workspace`, and `state_dir` at `src/fabriek/backends/docker/provider.py:23-36`; `startup_sandbox` has no `run_id` parameter at `backend.py:1612-1615` and constructs `DockerBackend` without one at `backend.py:1658-1666`. Without a Docker change, `docker ps --filter label=fabriek.run=<thread-id>` still returns nothing after the engine fix.

The Docker lifecycle paths need care once the stable run ID is reused. Names are derived from `_run_id` at `backend.py:592-601`; the provision name at `:634`; profile and proxy names at `:944-950`. The network is created at `:731-745` and the exec containers at `:761-781` without adopting an existing object. The registry entries carry `run_id`, `name`, and `pid` at `:735` and `:1230-1242`; `_verify_and_prune_registry` filters by `entry.get("run_id")` at `:1244-1267`; the startup reaper at `:1532-1595` removes an object by name whenever the recorded pid is dead, with no run-id filter. `close()` calls `merge_egress_events` at `:1208`, and that function reads and unlinks the events file at `:1399-1418`; `startup_sandbox` calls `backend.close()` on a create failure at `:1675-1679`. If two sessions share one run ID and therefore one set of names and one egress file, the second session's create collides, its failure close unlinks the first session's live audit file, and a later reaper can remove the first session's live containers or network by name. The orphan reaper only accepts 32-hex names (`_CONTAINER_NAME_RE` and `_NETWORK_NAME_RE` at `:95-97`), so a stable run ID such as `"run-1"` or `"conformance"` must not become the name component.

`BackendOpenRequest.run_id` is already part of the public plugin contract at `src/fabriek/plugin/contract.py:147`; no public type change is needed. The docstring at `contract.py:143-145` currently says "Identity for opening one run-scoped session", which reads as a per-open identity. `docs/plugin-api.md:184-185` says "A provider opens one run-scoped session. Sessions are never shared across runs or fanout entries." The first clause contradicts repeated opens and must be replaced; the second clause is still true and must be kept. `run_conformance` passes the fixed value `run_id="conformance"` at `src/fabriek/plugin/conformance.py:132-133`, so the documentation must scope the checkpoint-thread-ID statement to real pipeline runs. The docs test exists at `tests/test_plugin_docs.py`.

The current order also opens the backend before a resume checkpoint is checked. An invalid `--resume` can create a backend session, then fail with `No checkpoint found for thread ...`. The preflight cannot simply open `state_dir / CHECKPOINT_DB`: `state_dir.mkdir(parents=True, exist_ok=True)` is at `graph.py:391`, inside `_run_pipeline` after `provider.open` and `prepare`. `SqliteSaver.from_conn_string` calls `sqlite3.connect`, which raises `sqlite3.OperationalError: unable to open database file` when the parent directory does not exist.

The existing later check must remain authoritative. `graph.py:428-432` raises `No checkpoint found` after the real saver is opened. If the checkpoint disappears between the preflight and that check, the later check catches it; `run_pipeline`'s `finally` at `graph.py:347-360` calls `live.export()` and `live.close()`, so the opened session is cleaned up. The preflight is an early fail-fast, not a replacement.

One ordering constraint must survive the change. `run.commit_allowed = git_worktree_clean(Path.cwd())` is at `graph.py:410-414`, with the comment that it is computed before the checkpointer creates its database under `state_dir`, which would itself dirty the worktree. The real saver must stay inside `_run_pipeline` after that line. Hoisting it, or creating the database in `run_pipeline`, would silently disable auto-commit on a clean worktree. The existing commit assertions in `tests/test_graph.py` are the regression proof.

CLI/fanout orchestration, not `run_pipeline`, creates or reuses a worktree per fanout entry. A plain run executes in the current checkout. This plan does not add a workspace lock or claim an engine-wide one-run-per-worktree guarantee.

`CHANGELOG.md` is a tooling path, not a normal edit target for this change. It is an `additional_files` entry in `fabriek/pipeline.yaml:14`; `src/fabriek/engine/hostboundary.py:34` and `:64-80` classify it as a tooling path; `src/fabriek/engine/actions.py:189-198` and `:230` exclude tooling paths from the loop's `git add -A`. `planning-docs/084-remove-unreleased-changelog-section.md` removed `[Unreleased]` and records that the next release description is rebuilt from commits. This plan therefore does not edit `CHANGELOG.md`; a human can add a release note at publish time.

## Files

**Modify:**
- `src/fabriek/engine/graph.py` (compute the resume/thread ID before `provider.open`; preflight the resume checkpoint with a DB path existence check; pass `run_id=thread_id` to `BackendOpenRequest`; pass the thread ID into `_run_pipeline`; remove the later regeneration; keep the real saver after `commit_allowed`; keep the later checkpoint check).
- `src/fabriek/backends/docker/provider.py` (pass `run_id=open_request.run_id` to `startup_sandbox`).
- `src/fabriek/backends/docker/backend.py` (add an optional `run_id` to `startup_sandbox` and `DockerBackend`; use it for `self._run_id` when supplied; add `self._resource_id` for per-session lifecycle names, the egress event file, and registry ownership; keep the random fallback for direct construction; leave the export root random; add `resource_id` to registry entries and filter `_verify_and_prune_registry` by it; hold `_file_lock` across the prune's read-modify-write; use `_resource_id` for the profile and proxy names at `:944` and `:950` and pass `name=self._provision_container` at `:797-799`; add an optional `name` to `docker_provision_payload`).
- `src/fabriek/plugin/contract.py` (docstring only: `run_id` is the stable run identity, repeated opens are the same run, and a backend must not use it alone as a unique lifecycle resource name).
- `docs/plugin-api.md` (replace the one-session clause; state the stable identity, repeated opens, per-open lifecycle resources or adoption, and the fixed conformance value; retain the "sessions are never shared across runs or fanout entries" guarantee).
- `tests/test_run_pipeline_backend.py` (fresh identity, valid resume identity, missing-DB invalid resume, state-dir-without-DB invalid resume, existing-DB unknown-thread invalid resume, direct `_run_pipeline` identity, direct `_run_pipeline` later-check regression).
- `tests/test_docker_backend_package.py` (provider forwards the open request's run ID; Docker sandbox uses the supplied run ID for labels and a per-session resource ID for names; random fallback still works; repeated opens are distinct; the reaper and registry prune do not touch another session's resources).
- `tests/test_isolation.py` (startup_sandbox forwards the run ID to the constructed backend; update the close tests at `:1705-1716`, `:1983-1994`, and `:1970-1981` to carry `resource_id` so they still prove their branches).
- `tests/test_plugin_docs.py` (pin the new `run_id` wording and assert the old one-session sentence is gone).

**Delete:** none.

**Read (context only):**
- `src/fabriek/plugin/contract.py` (`BackendOpenRequest`).
- `src/fabriek/engine/compose.py` (backend selection and live session).
- `tests/support/host_backend.py` (thin host provider; the recorder is `_RecordingProvider` in `tests/test_run_pipeline_backend.py`).
- `tests/test_graph.py` (existing resume and commit behavior).
- `docs/plugin-api.md` (current open-request wording).
- `src/fabriek/plugin/conformance.py` (fixed `run_id="conformance"`).
- `tests/conftest.py` (engine-level Docker tests replace `build_peer_backend` and discard the open request).
- `src/fabriek/engine/hostboundary.py` and `src/fabriek/engine/actions.py` (tooling-path exclusion; no edit).
- `planning-docs/084-remove-unreleased-changelog-section.md` (release-description process; no edit).

## Design

1. **One identity is computed first.** At the start of `run_pipeline`, compute `resume = getattr(args, "resume", None)` and `thread_id = resume or uuid.uuid4().hex`. This happens before the backend registry selection, `provider.open`, `prepare`, and `_run_pipeline`.
2. **Resume is preflighted before the backend opens.** When `resume` is set, compute `db_path = state_dir / CHECKPOINT_DB`. If `db_path` does not exist, raise `ValueError(f"No checkpoint found for thread {thread_id!r} in {db_path} - nothing to resume.")` without opening the database or creating `state_dir`. If it exists, open `SqliteSaver.from_conn_string(str(db_path))` in a short-lived `with`, call `get_tuple({"configurable": {"thread_id": thread_id}})`, close it, and raise the same error when the result is None. Do not call `provider.open`. Fresh runs skip this check. The missing-DB path creates no state dir or DB file. If the DB file already exists, `get_tuple` may let `SqliteSaver` run its schema setup on that existing file; that is the existing database's metadata, not a new run artifact.
3. **The backend receives the thread ID.** Pass `run_id=thread_id` to `BackendOpenRequest`. This is the same value the checkpoint and `Run.start` use; the unit-15 plugin ledger and run lease (future work) can use it.
4. **`_run_pipeline` no longer generates an identity.** Add a `thread_id` parameter and use it for `config["configurable"]["thread_id"]`. Keep `resume` as the mode switch. Do not regenerate `thread_id` inside the function.
5. **The later checkpoint check remains authoritative.** Keep `graph.py:428-432` even though the preflight usually catches an invalid resume. A checkpoint can disappear between the preflight and `_run_pipeline`; the later check raises, and `run_pipeline`'s `finally` exports and closes the live session. Do not remove the later check as dead code.
6. **The Docker production path uses the stable run ID for labels and a per-session resource ID for names.** `build_peer_backend` passes `run_id=open_request.run_id` to `startup_sandbox`. `startup_sandbox` and `DockerBackend` accept an optional `run_id`. `DockerBackend` sets:
   - `self._run_id = run_id or uuid.uuid4().hex` for `fabriek.run` labels, the registry `run_id` field, and diagnostics.
   - `self._resource_id = uuid.uuid4().hex if run_id is not None else self._run_id` for the exec and network container names, the run network name, the provision container name, the profile and proxy container names, the egress events file path, and the registry `resource_id` field.
   The payload builders receive `run_id=self._run_id` for the label and explicit names derived from `_resource_id` (`name=self._container`, `name=self._network_container`, `network_name=self._run_net`, `name=self._provision_container`, and the profile/proxy names). `_start_profile` at `:944` uses `f"{self._resource_id}-exec-{key[0][:16]}"`; the proxy at `:950` uses `proxy_container_name(self._resource_id, key[0][:16])`; `provision()` at `:797-799` passes `name=self._provision_container` to `docker_provision_payload`. `docker_provision_payload` gains an optional `name` parameter with `provision_container_name(run_id)` as the default. The network create keeps `--label fabriek.run=self._run_id` and the `_resource_id` network name. Direct `DockerBackend` construction without a run ID keeps the old random identity for both fields. The export root remains `state_dir/exports/<random uuid>`; it is local staging, not a resource identity.
7. **Registry ownership is per session and the prune is locked.** `_register_network` and `_register_container` add `"resource_id": self._resource_id` to each entry. `_verify_and_prune_registry` filters on `resource_id`, so one session's close cannot prune another session's entries; entries without `resource_id` from an older version are left to the name-keyed reaper. The prune performs its read-modify-write under the existing `_file_lock(self._iso_state_dir / CONTAINER_REGISTRY)` at `:1366-1382`, the same lock `_append_registry_record` at `:1477-1485` and `reap_orphaned_containers` at `:1532-1550` use, so a concurrent close and append cannot drop the other session's entry. The reaper still removes by name, which is safe because the name includes the per-session `_resource_id` (32 hex) and the reaper regex therefore continues to match even when the stable run ID is `"run-1"` or `"conformance"`. The egress events path is `egress_events_path(state_dir, self._resource_id)`, so a failed second session's close reads and unlinks only its own file; the event records themselves carry hostname, allowed, and timestamp, not a run-id field, so this plan does not change the audit schema.
8. **The public contract describes repeated opens and per-open resource ownership.** `BackendOpenRequest.run_id` is the stable identity of the run, not of the session. It is generated once for a fresh run and reused unchanged on `--resume`. The engine may open a session for the same `run_id` more than once over the life of a run. A backend must not use `run_id` alone as a unique lifecycle resource name when two opens can coexist; it must either include a per-open component in the name or adopt an existing resource, and it must never delete a resource it does not own. The existing guarantee "sessions are never shared across runs or fanout entries" remains: repeated opens are sequential or separately named sessions, never one session shared by two runs. `run_conformance` passes the fixed value `conformance`, so the checkpoint-thread-ID statement applies to real pipeline runs. The unit-15 plugin's run lease is the separate mechanism that serializes execution of one run across machines.
9. **No `run_scope` and no worktree lock.** `run_scope` is a unit-15 branch concept, not present in `src/fabriek` on main. CLI/fanout orchestration creates or reuses a worktree per fanout entry; a plain run executes in the current checkout. This plan does not add a workspace lock. The run identity is the thread ID; the plugin can key its run lease by `(cluster_id, namespace, thread_id)`, and the profile lease remains separate. The one-active-run-per-worktree rule is an operating rule for an embedder, not an engine-enforced guarantee.
10. **No changelog edit.** `CHANGELOG.md` is a tooling path excluded from the loop commit, and plan 084 removed `[Unreleased]`; the next release description is rebuilt from commits. The behavior changes are recorded in this plan and in the commit message, not in `CHANGELOG.md`. A human may add a release note at publish time.
11. **Rejected alternatives.** A fresh UUID persisted before opening the backend was rejected because the checkpoint already has a stable thread ID and `--resume` already consumes it. A backend-generated identity was rejected because the backend must not own orchestration identity. A worktree-path lock was rejected for this plan because the CLI/fanout orchestration, not the engine, gives each entry its worktree, and the plugin run lease is the cross-machine serialization; a direct embedder sharing a worktree must not run two active runs in it. Keeping `_run_id` as the lifecycle resource name was rejected because the names would collide. The registry `_file_lock` already exists for `_append_registry_record` and the reaper, so the plan applies it to the remaining unprotected writer rather than adding a new coordination mechanism. Creating the state dir or database in the preflight was rejected because it can dirty the worktree before `git_worktree_clean`. A required `run_id` on `DockerBackend` was rejected because direct integration-test construction would need a synthetic value, so the optional fallback is retained.

## Behavior changes

- An invalid `--resume` now fails before the backend opens. A missing state dir or DB raises before creating either; an existing DB with an unknown thread raises before `provider.open`. The later check remains authoritative for the race, and `run_pipeline`'s `finally` closes the live session if the later check is reached.
- The built-in Docker backend now labels resources with the stable run ID while naming lifecycle resources with a per-session resource ID. This changes container, network, provision, proxy, and egress file names for production runs; direct `DockerBackend` construction without a run ID keeps the old random identity for names.
- Two sessions for the same run ID no longer collide on names, prune each other's registry entries, or delete each other's resources. The registry prune holds the existing registry lock, so a concurrent close and append cannot drop the other session's entry. The stable run ID remains the label and correlation value.
- No `CHANGELOG.md` edit; the next release description is rebuilt from commits per plan 084.

## Concurrency model

The plan adds no new lock, lease, actor, queue, retry loop, or state machine. It reuses the existing Docker registry `_file_lock` for the prune. The engine still runs one pipeline per process. The only new check-then-act is the resume preflight: it reads the checkpoint before `provider.open`, and the existing check at `graph.py:428-432` remains authoritative. If the checkpoint disappears between the two, the later check raises and `run_pipeline`'s `finally` exports and closes the session. The preflight only avoids opening a backend for the common invalid-resume case.

Two processes can resume the same thread concurrently. This is true before and after the plan; this plan does not add a run lease or cross-process serialization. The Docker backend uses a per-session resource ID for lifecycle names and the egress file, so a second session cannot collide with, prune, or delete a live session's resources; the stable run ID is only a label and correlation value. `_verify_and_prune_registry`, `_append_registry_record`, and `reap_orphaned_containers` all hold the same registry `_file_lock`, so a concurrent close and append cannot drop an entry. The unit-15 run lease is the separate cross-machine serialization and is out of scope.

A plain `run_pipeline` executes in the current checkout. Two different runs in the same checkout with different thread IDs are not serialized by this plan; the operating rule for an embedder is one active run per worktree, and the CLI/fanout orchestration provides the worktree per entry. The engine does not enforce it.

TLA+ gate: PASS. The `/verify-fsm --advisory --design` model checks the registry close, append, and reaper under the existing file lock: 41 states generated, 41 distinct, depth 9, no error, invariants TypeOK, NoDeadlock, NoLostLive, and LockConsistency. The unit-15 lock lifecycle model was updated separately with the thread ID invariant and passes at 231 generated states, 126 distinct, depth 31.

## Dead code to remove

None. The later `thread_id = resume or uuid.uuid4().hex` assignment is removed, but the consolidated fresh-run identity still calls `uuid.uuid4().hex` once, so `import uuid` remains used. The Docker `self._run_id = uuid.uuid4().hex` becomes `run_id or uuid.uuid4().hex`; the fallback is retained for direct construction. The later checkpoint check at `graph.py:428-432` is deliberately retained, not dead code. No public symbol is removed.

## Assumptions

- Verified: `run_pipeline` opens the backend at `graph.py:334-339` with a fresh UUID before `_run_pipeline` at line 350.
- Verified: `_run_pipeline` computes the thread ID at `graph.py:393-394`, uses it for `Run.start` at line 405, and checks the checkpoint at lines 428-432.
- Verified: `state_dir.mkdir` is at `graph.py:391`, inside `_run_pipeline` after `provider.open`; a missing parent makes `SqliteSaver.from_conn_string` raise `OperationalError`.
- Verified: `SqliteSaver.get_tuple(config)` returns the latest checkpoint or None for a thread ID in the installed LangGraph version.
- Verified: `BackendOpenRequest.run_id` exists at `contract.py:147`; the docstring says "Identity for opening one run-scoped session."
- Verified: the Docker sandbox sets `self._run_id` at `backend.py:591`, labels resources at `backend.py:422`, `:490`, and `:739`, and the provider forwards only `pipeline_path`, `workspace`, and `state_dir` at `provider.py:23-36`; `startup_sandbox` has no run-id parameter.
- Verified: Docker names at `backend.py:592-601`, `:634`, and `:944-950`; registry entries at `:735` and `:1230-1242`; `_verify_and_prune_registry` filters by `run_id` at `:1244-1267`; the reaper removes by name at `:1532-1595`; `close()` calls `merge_egress_events` at `:1208`; `merge_egress_events` reads and unlinks the file at `:1399-1418`; `startup_sandbox` calls `backend.close()` on failure at `:1675-1679`; the reaper regex requires 32-hex names at `:95-97`.
- Verified: `_verify_and_prune_registry` reads at `:1249` and writes at `:1267` without `_file_lock`; `_append_registry_record` uses it at `:1477-1485`, and `reap_orphaned_containers` uses it at `:1532-1550`.
- Verified: the profile name at `:944` uses `f"{self._run_id}-exec-..."`; the proxy name at `:950` uses `proxy_container_name(self._run_id, ...)`; `provision()` at `:797-799` calls `docker_provision_payload(run_id=self._run_id, ...)`, whose default name at `:524` is `provision_container_name(run_id)`.
- Verified: the close tests at `tests/test_isolation.py:1705-1716`, `:1983-1994`, and `:1970-1981` write entries with only `run_id`; they must be updated for the `resource_id` filter.
- Verified: direct `DockerBackend` construction in `tests/test_isolation_integration.py`, `test_secrets_integration.py`, `test_hostboundary_integration.py`, and `test_isolation.py` passes no run ID, so the fallback must stay optional.
- Verified: `run_conformance` passes `run_id="conformance"` at `conformance.py:132-133`; the docs test exists at `tests/test_plugin_docs.py`.
- Verified: `run.commit_allowed` is computed before the checkpointer creates its database at `graph.py:410-414`; `git_worktree_clean` is `git status --porcelain`.
- Verified: `run_pipeline`'s `finally` at `graph.py:347-360` exports and closes the live session when `_run_pipeline` raises.
- Verified: `CHANGELOG.md` is an `additional_files` tooling path in `fabriek/pipeline.yaml:14`; `hostboundary.py:34` and `:64-80` classify it, and `actions.py:189-198` and `:230` exclude tooling paths from the loop commit. Plan 084 removed `[Unreleased]`.
- Unverified: whether any external backend currently treats `run_id` as a fresh per-open value. Accepted under the documented repeated-open and per-open-resource contract; the engine cannot inspect external plugins. The in-tree host and Docker tests prove the engine passes the value.
- Accepted: an invalid resume now fails before any backend session is opened. The missing-DB path creates no state dir or DB file; an existing DB may have `SqliteSaver` schema setup run against it by `get_tuple`.
- Accepted: direct `DockerBackend` construction without a run ID keeps the random fallback; only the production provider path is required to use the thread ID.
- Accepted: two concurrent resumes of the same thread are not serialized by this plan; the Docker backend isolates their resources by per-session names, the public contract forbids deleting another session's resources, and the separate unit-15 run lease is the cross-machine serialization.
- Accepted: no `CHANGELOG.md` edit; the next release description is rebuilt from commits per plan 084.
- Accepted: the Docker egress audit record remains anonymous; the per-session file path is the session correlation, and adding a `run_id` field to the egress event schema is out of scope.

## Tests

- `tests/test_run_pipeline_backend.py`:
  - `test_fresh_run_passes_the_checkpoint_thread_id_to_the_backend`: after a host-backend run, `_RecordingProvider.request.run_id` is present, and `SqliteSaver.get_tuple` finds that thread in the checkpoint DB.
  - `test_resume_passes_the_supplied_thread_id_to_the_backend`: run once, capture the request run ID, run again with `resume=<id>`, and assert the second provider request uses the same ID.
  - `test_a_resume_without_a_checkpoint_does_not_open_the_backend`: use a state dir that does not exist; expect `ValueError` with the "No checkpoint found" message, `provider.request is None`, and no created state dir or checkpoint DB.
  - `test_a_resume_with_a_state_dir_but_no_checkpoint_does_not_create_the_db`: create the state dir, omit the DB; expect `ValueError` and the DB still missing.
  - `test_a_resume_with_an_existing_db_but_unknown_thread_does_not_open_the_backend`: run once to create the DB and a checkpoint for thread A; reset `provider.request = None`; run with `resume="missing-thread"`; expect `ValueError` and `provider.request is None`.
  - `test_direct_run_pipeline_uses_the_supplied_thread_id`: update the direct `_run_pipeline` call at `tests/test_run_pipeline_backend.py:269` with a known `thread_id`; assert the checkpoint DB contains that thread and the Run identity uses it. There is no backend request on this path; do not assert one.
  - `test_the_later_unknown_thread_check_remains`: call `_run_pipeline` directly with an existing DB for thread A, `thread_id="missing-thread"`, and `resume="missing-thread"`; expect `ValueError`. This pins `graph.py:428-432` as the authoritative guard, independent of the preflight.
- `tests/test_docker_backend_package.py`:
  - `test_build_peer_backend_passes_the_open_request_run_id`: monkeypatch `fabriek.backends.docker.backend.startup_sandbox`, call `provider_module.build_peer_backend` with a valid `pipeline_path` and `run_id="run-1"`, and assert the `run_id` keyword is `"run-1"`.
  - `test_docker_backend_uses_a_supplied_run_id`: construct `DockerBackend` with `run_id="run-1"` and a fake runner; assert `_run_id == "run-1"`, `_resource_id` is a 32-hex string different from `"run-1"`, `_container`, `_network_container`, `_run_net`, `_provision_container`, and `_egress_events_path` use `_resource_id`, the captured execution payload has `--label fabriek.run=run-1` and `--name <resource_id>-exec`, and the captured network create payload has `--label fabriek.run=run-1` and the `_resource_id` network name.
  - `test_profile_proxy_and_provision_names_use_the_resource_id`: call `_start_profile` with a fake runner and a minimal mount set and egress policy; assert the captured legacy and networked exec create payload names start with `_resource_id`, the captured proxy payload name uses `proxy_container_name(_resource_id, ...)`, and `provision()` captures a payload whose `--name` is `_provision_container` and whose `--label fabriek.run` is `run-1`.
  - `test_base_export_payload_uses_the_resource_id`: set `_export_root`, call `_create_base_export_container` with a fake runner, and assert the captured base-export payload `--name` uses `_resource_id` and the `fabriek.run` label is `run-1`.
  - `test_two_sessions_with_the_same_run_id_use_distinct_resource_names`: construct two backends with `run_id="run-1"`; assert both `_run_id` values are `"run-1"`, their `_resource_id`, container, network, provision, and egress path values differ, and both captured payloads carry the same `fabriek.run=run-1` label.
  - `test_docker_backend_without_a_run_id_keeps_a_random_fallback`: construct without `run_id` and assert `_run_id` is a 32-character hex string and `_resource_id == _run_id`.
  - `test_reaping_a_dead_session_does_not_remove_a_live_sessions_resources`: write registry entries for a dead session and a live session with distinct 32-hex names; call `reap_orphaned_containers` with a fake runner; assert only the dead session's name is removed and the live session's entry and name are untouched.
  - `test_verify_and_prune_registry_does_not_prune_another_sessions_entries`: write two entries with the same `run_id` but different `resource_id` values; call one backend's `_verify_and_prune_registry` with a fake runner that reports both objects gone; assert the other session's entry remains.
  - `test_verify_and_prune_registry_keeps_a_legacy_entry_without_resource_id`: write an entry with only `run_id` and a 32-hex name; call `_verify_and_prune_registry`; assert the legacy entry remains for the name-keyed reaper.
  - `test_verify_and_prune_registry_waits_for_the_registry_lock`: write one entry for this session; acquire `_file_lock(state / CONTAINER_REGISTRY)`; start a thread calling `_verify_and_prune_registry`; assert the thread is alive and the entry remains; release the lock, join, and assert the entry is pruned.
- `tests/test_isolation.py`:
  - `test_close_prunes_own_registry_entries`: add `"resource_id": backend._resource_id` to the own entry and a different `resource_id` to the other entry; the assertion still keeps `other`.
  - `test_close_keeps_entry_when_rm_fails_and_container_survives`: add `"resource_id": backend._resource_id` so the filter matches and the failed-removal path is actually exercised.
  - `test_close_prunes_entry_after_verified_removal`: add `"resource_id": backend._resource_id`.
  - `test_profile_entry_exists_when_create_fails`: change the expected name from `f"{backend._run_id}-exec-{key[:16]}"` to `f"{backend._resource_id}-exec-{key[:16]}"`, matching the profile name call site.
  - `test_startup_sandbox_forwards_the_run_id`: use the existing fake runner and temp workspace; call `startup_sandbox(..., run_id="run-1")`; assert the returned backend's `_run_id == "run-1"` and its `_resource_id` is a 32-hex string. This proves the forwarding line from `startup_sandbox` into `DockerBackend`, not only the provider and constructor.
- `tests/test_plugin_docs.py`:
  - `test_doc_defines_run_id_as_the_stable_run_identity`: assert the docs state that `run_id` is the checkpoint thread ID for real pipeline runs, reused on resume, that repeated opens of the same run must use per-open lifecycle resources or adopt an existing resource, that a backend must never delete a resource it does not own, and that conformance passes a fixed value. Assert the old "A provider opens one run-scoped session" clause is gone and the "sessions are never shared across runs or fanout entries" guarantee remains.
- `tests/test_graph.py`: existing resume and commit tests remain green and are the regression proof for checkpoint ordering and auto-commit. `test_happy_path_commits` catches hoisting the real saver; `test_resume_unknown_thread_fails` now hits the missing-DB preflight branch.
- `tests/test_repo_ascii.py` and `tools/check_no_em_dash.py`: unchanged gates.

## Verification plan

1. Focused: `pytest tests/test_run_pipeline_backend.py tests/test_graph.py tests/test_docker_backend_package.py tests/test_isolation.py tests/test_plugin_docs.py -q`.
2. Full non-Docker: `pytest tests/ -m "not docker" -q`.
3. Docker-marked: `pytest tests/ -m docker -q` when a daemon is available.
4. Gates: `pytest tests/test_repo_ascii.py -q`, `python3 tools/check_no_em_dash.py`, `git diff --check`.
5. Manual probe:
   - Fresh host run with the recording provider: `request.run_id` equals the thread ID in the v2 checkpoint DB.
   - Valid resume: the second provider request uses the same ID.
   - Invalid resume with a missing state dir: "No checkpoint found" before any backend session; no state dir or DB created.
   - Invalid resume with an existing DB but unknown thread: "No checkpoint found" before any backend session; the recording provider's `request` is None.
   - Docker, observed during the run before close: `docker ps --filter label=fabriek.run=<thread_id>` shows the execution container, `docker inspect` shows the label, and `docker network ls` shows a `<resource_id>-net` network. The `--rm` container is gone after close, so the probe must observe before close.
   - Two sessions with the same run ID: distinct containers, networks, and egress files; both carry the same `fabriek.run` label.
6. Grep proof:
   - `graph.py` has no backend `run_id=uuid.uuid4().hex` at the open and only one fresh-identity `uuid.uuid4().hex` use.
   - `provider.py` contains `run_id=open_request.run_id`.
   - `backend.py` uses `run_id or uuid.uuid4().hex` for `_run_id`, uses `_resource_id` for the names and egress path (including the profile name at `:944`, the proxy name at `:950`, and the provision payload name at `:797-799`), filters `_verify_and_prune_registry` by `resource_id`, and holds `_file_lock` across its read-modify-write.
   - `docs/plugin-api.md` and `contract.py` mention repeated opens and per-open lifecycle resources; the old "A provider opens one run-scoped session" sentence is gone.
   - `CHANGELOG.md` is not modified.

## Out of scope

- Implementing the AKS plugin run lease or profile lease.
- Adding a Docker run lease or cross-process serialization for repeated opens.
- Removing `run_scope` from the unit-15 branch; it is not present in `src/fabriek` on main.
- Changing the checkpoint schema or the public plugin value types.
- Changing fanout, view, or cancellation behavior.
- Any new CLI flag.
- Changing the Docker export root's random staging path.
- Editing `CHANGELOG.md`; the next release description is rebuilt from commits per plan 084.
- Adding an engine-wide workspace lock or local run lock; the operating rule for an embedder is one active run per worktree, the Docker backend isolates resources per session, and the plugin's run lease is separate.
- Revising the approved unit-15 AIDLC docs; that is a separate revision pass with an audit entry.
- Adding a `run_id` field to the Docker egress event schema; the per-session file path is the session correlation, and the durable `sandbox-audit.jsonl` record remains anonymous.

## Sequencing

This is a core prerequisite for the AKS plugin run lease and resume work. It lands on a new branch off `main`, independently of the unit-15 plugin branch. It must merge before the plugin uses the checkpoint thread ID for its ledger, labels, or run lease.

One commit is sufficient. Do not edit `CHANGELOG.md`; a human can add a release note at publish time. Do not merge without explicit instruction.

## Decisions (recorded ready)

1. The checkpoint thread ID is the run identity.
2. The thread ID is computed once before the backend opens.
3. Fresh runs generate the thread ID; `--resume` uses the supplied thread ID.
4. A resume is validated against the v2 checkpoint before any backend session is opened; the later check at `graph.py:428-432` remains authoritative.
5. The preflight checks that the checkpoint DB path exists; a missing DB raises the existing error without creating the state dir or DB. An existing DB may have `SqliteSaver` schema setup run against it by `get_tuple`.
6. `BackendOpenRequest.run_id` receives the thread ID.
7. `_run_pipeline` receives the thread ID and does not regenerate it.
8. The real saver remains inside `_run_pipeline` after `commit_allowed`; the preflight uses its own short-lived connection.
9. The Docker provider threads `open_request.run_id` into `startup_sandbox` and `DockerBackend`; direct construction keeps the random fallback.
10. `DockerBackend` uses `_run_id` for `fabriek.run` labels, registry correlation, and diagnostics, and a per-session `_resource_id` for lifecycle names, the egress file path, and registry ownership. The egress event records themselves carry no run-id field; the file path is the session correlation.
11. Registry entries carry `resource_id`; `_verify_and_prune_registry` filters by it and holds `_file_lock` across its read-modify-write, and the name-keyed reaper is safe because names include the per-session `_resource_id` and remain 32-hex.
12. `BackendOpenRequest.run_id` is documented as the stable run identity, reused on repeated opens; a backend must use per-open lifecycle resources or adopt, and must never delete a resource it does not own; conformance uses a fixed value.
13. No `run_scope` and no workspace or worktree lock are added; CLI/fanout orchestration, not the engine, gives each entry its worktree.
14. The public plugin API types are unchanged; contract and docs wording change.
15. The AKS plugin run lease and profile lease are separate work.
16. No checkpoint schema change and no data migration.
17. No `CHANGELOG.md` edit; the next release description is rebuilt from commits per plan 084.

## Review findings (recorded ready)

Round 1 found two Critical, five Important, and eleven Minor findings (duplicates across the two reviewers counted once). All were applied or rejected as noted; the plan was revised before round 2.

Round 1, structure and coverage:
- Critical: Docker labels kept a separate random identity, contradicting the goal. Applied: Docker provider and backend thread `open_request.run_id`; the goal, evidence, design, files, tests, and verification name the Docker path.
- Important: the preflight was specified before `state_dir` is created. Applied: the preflight checks the DB path and raises without creating the dir or DB; the missing-state-dir and state-dir-without-DB tests were added.
- Important: the direct `_run_pipeline` test cannot assert a backend request. Applied: the test asserts the checkpoint and Run identity only; the plan states there is no backend request on that path.
- Important: the Docker coverage claim overstated the existing tests. Applied: Docker unit tests were added; the external-plugin risk is accepted under the documented contract.
- Minor: `_RecordingProvider.requests` does not exist. Applied: the test asserts `provider.request is None`.
- Minor: `tests/support/host_backend.py` is not a recorder. Applied: the read note points to `_RecordingProvider`.
- Minor: the docs test exists. Applied: `tests/test_plugin_docs.py` is in Files and Tests.
- Minor: `run_scope` is not in `src/fabriek` on main. Applied: noted as a unit-15 branch concept.
- Minor: the conformance path uses a fixed value. Applied: docs are scoped; the docs mention `conformance`, and the contract docstring describes repeated opens.
- Minor: the concurrency statement was in Assumptions. Applied: a `## Concurrency model` section was added.
- Minor: the worktree guarantee is a CLI/fanout property. Applied: the design and concurrency model call it an operating rule for an embedder, not an engine guarantee.

Round 1, assumptions and blind spots:
- Critical: Docker resource identity and labels stayed random. Applied: same Docker threading as the structure review.
- Critical: the preflight cannot open the DB when `state_dir` is missing. Applied: same DB path existence check and new tests.
- Important: "No public plugin API change" is true for types only; the behavior change is real. Applied: the contract docstring and docs state the stable identity, repeated opens, and per-open resource ownership; the conformance fixed value is scoped.
- Important: the fresh-run checkpoint timing is the auto-commit safety rule. Applied: design 6 keeps the real saver after `commit_allowed`; the preflight uses a short-lived connection; the existing commit tests are the regression proof.
- Important: "Concurrency: none" was unsupported and the worktree guarantee was false. Applied: the `## Concurrency model` section records the check-then-act, concurrent resumes, and shared-checkout cases; the worktree claim is an operating rule.
- Minor: docs test exists. Applied: `tests/test_plugin_docs.py` is listed and tested.
- Minor: `_RecordingProvider.requests`. Applied: `provider.request is None`.
- Minor: the direct `_run_pipeline` test cannot assert a backend request. Applied: checkpoint and Run identity only.
- Minor: `import uuid` would be unused. Rejected: the consolidated fresh-run identity still uses `uuid.uuid4().hex` once, so the import remains used.
- Minor: the contract docstring still describes a per-session identity. Applied: `src/fabriek/plugin/contract.py` is in Files for the docstring update.
- Minor: no CHANGELOG entry. Superseded by round 2: no `CHANGELOG.md` edit; the next release description is rebuilt from commits.
- Minor: the manual probe is not observable with the default Docker backend. Applied: the probe uses the recording host provider and observes the Docker label during the run.

Round 2 found one Critical, three Important, and ten Minor findings (duplicates across the two reviewers counted once; the preflight/later-check gap is one finding). All were applied; this was the revision before the round 3 check.

Round 2, structure and coverage:
- Critical: once `_run_id` is the stable thread ID, the Docker registry and reaper are unsafe. Resource names collide, `close()` on a failed second session unlinks the first session's live egress audit file, the reaper removes by name when the recorded pid is dead, and the reaper regex only accepts 32-hex names, so `"run-1"` or `"conformance"` would leave unreapable entries. Applied: stable `run_id` for labels and registry correlation; per-session `_resource_id` for all lifecycle names and the egress file path; `resource_id` in registry entries and `_verify_and_prune_registry`; the reaper still sees 32-hex names; repeated-open, reaper-isolation, and registry-prune tests.
- Important: the preflight's `get_tuple() is None` branch had no test. Applied: `test_a_resume_with_an_existing_db_but_unknown_thread_does_not_open_the_backend`.
- Important: the Docker unit tests did not exercise `startup_sandbox` forwarding. Applied: `test_startup_sandbox_forwards_the_run_id` in `tests/test_isolation.py`.
- Minor: "runtime rule" overstates enforcement. Applied: "operating rule for an embedder".
- Minor: "ledger entry" and "plugin ledger" are unit-15 concepts not in the tree. Applied: marked as unit-15 future work.
- Minor: "the preflight leaves no artifact" is too broad. Applied: the missing-DB path creates no state dir or DB; an existing DB may have schema setup run by `get_tuple`.
- Minor: review counts did not match the list. Applied: round 1 is recorded as two Critical, five Important, eleven Minor; round 2 as one Critical, three Important, ten Minor, with duplicates across the two reviewers counted once.
- Minor: "resolved by the public contract and docs update" is not a resolution for external backends. Applied: "accepted under the documented contract".
- Minor: the Docker payload test was a pure-function test. Applied: the backend-level test captures the payloads the backend passes to the fake runner, including the network create label.

Round 2, assumptions and blind spots:
- Critical: repeated opens of the same run ID can delete a live session's egress audit file and collide on names. Applied: same per-session resource ID design; the egress path uses `_resource_id`; the registry filters by `resource_id`; the repeated-open and reaper tests cover the deletion path.
- Important: `CHANGELOG.md` has no valid landing place and is a tooling path the loop cannot commit. Applied: no `CHANGELOG.md` edit; the behavior changes are recorded in the plan and the commit message; plan 084's release-description process applies.
- Important: the existing-DB/unknown-thread preflight and the later check were untested. Same preflight/later-check gap as the structure review; counted once. Applied: the existing-DB test and the direct `_run_pipeline` later-check test.
- Minor: the old docs sentence contradicts repeated opens. Applied: replace it and assert its removal.
- Minor: the `Concurrency: none` label conflicts with the plan skill's check-then-act trigger. Applied: `## Concurrency model` states the actors and the existing registry lock; round 3 later ran the TLA+ gate to PASS.
- Minor: the ledger and run lease claims are unit-15, not in `src/fabriek` on main. Applied: marked as future work.
- Minor: the invalid-resume ordering and Docker resource-name behavior changes were missing from the changelog/out-of-scope record. Applied: a `## Behavior changes` section and Out of scope note; no changelog edit.
- Minor: the Docker network label and the manual probe timing were unverified. Applied: the backend test asserts the network create label; the manual probe observes `docker ps` and `docker network ls` during the run before close.

Round 3 found one Critical, five Important, and two Minor findings (duplicates across the two reviewers counted once). All are applied; no round 4 review is required.

Round 3, structure and coverage:
- Important: the `resource_id` prune filter breaks existing close tests that write entries with only `run_id` (`tests/test_isolation.py:1705-1716`, `:1983-1994`; `:1970-1981` stops proving the survived-container branch). Applied: those tests are listed in Files and Tests and now carry `resource_id`; no `resource_id or run_id` fallback is added.
- Important: the profile, proxy, and provision names are not pinned at their runtime call sites (`backend.py:944`, `:950`, `:797-799`, default at `:524`). Applied: the design names each call site; `test_profile_proxy_and_provision_names_use_the_resource_id` captures the actual payloads.
- Important: `_verify_and_prune_registry` is an unlocked read-modify-write and can drop a concurrent append (`backend.py:1244-1267`; lock at `:1366-1382`). Applied: the prune holds `_file_lock`; `test_verify_and_prune_registry_waits_for_the_registry_lock` proves it.
- Minor: the round-2 Important count was two; the list has three unique findings (preflight/later check, startup_sandbox forwarding, CHANGELOG). Applied: the counts are corrected; the preflight/later-check gap is counted once.
- Minor: the "egress event records" claim has no implementation (`egress_proxy.py:302-314`, `backend.py:1399-1419`). Applied: the claim is dropped; the egress file is per-session by path and the audit schema is unchanged.

Round 3, assumptions and blind spots:
- Critical: the egress event records have no stable run ID, so the plan's correlation claim is false and the durable audit record is anonymous. Applied: the claim is dropped; the egress file is per-session by path; the audit schema is unchanged and the limitation is recorded in Out of scope. The separate audit-correlation work is not silently claimed.
- Important: `_verify_and_prune_registry` is still an unlocked read-filter-write and can drop a concurrent append. Same finding as the structure review; applied with `_file_lock` and the lock test.
- Important: the Docker payload names for the base export, legacy exec, and networked exec paths are not pinned. Applied: the tests now capture the base-export payload, both exec payloads, the proxy payload, and the provision payload.
- Important: `TLA+: N/A` is not defensible when the plan has a `## Concurrency model`. Applied: the `/verify-fsm --advisory --design` gate ran; PASS at 41 generated states, 41 distinct, depth 9, invariants TypeOK, NoDeadlock, NoLostLive, LockConsistency, recorded below.
- Important: replacing the docs paragraph could drop the "sessions are never shared across runs or fanout entries" guarantee. Applied: the guarantee is kept in the docs and pinned in `tests/test_plugin_docs.py`.
- Minor: legacy registry entries without `resource_id` are stated but not tested, and the existing profile-name test uses `_run_id`. Applied: a legacy-entry prune test and the profile-name test update are listed.

TLA+: PASS. `/verify-fsm --advisory --design` modeled the Docker registry close, append, and reaper under the existing `_file_lock`: 41 states generated, 41 distinct, depth 9, no error. Invariants checked: TypeOK, NoDeadlock, NoLostLive, LockConsistency. Model: `.fsm/main/fsm/RegistryCloseLock.tla` (gitignored). The unit-15 lock lifecycle model with the thread ID invariant was run separately and passed at 231 generated states, 126 distinct, depth 31.
