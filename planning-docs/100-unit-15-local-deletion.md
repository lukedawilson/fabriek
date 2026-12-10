# Unit 15 local deletion reconciliation - Plan

> **Status: APPROVED (apply after 097 and 098; assumptions review fixes applied)**

**Goal:** After a safe export, delete a local seeded file or symlink only when a complete seed baseline matches the current claim, the validated remote inventory no longer contains the path, the path is inside a declared writable root, and the local object is unchanged since seeding. Preserve every local edit, new file, directory, FIFO, socket, device, excluded path, `.git` component, and state directory path. Run the whole pass under plan 097's run Lease and fence, and report every deletion, preservation, and skip.

**Size:** Large. One persistent baseline store, one deletion pass, filesystem primitives, inventory validation, session and CLI lifecycle changes, a migration rule for pre-100 preserved runs, and a committed TLA model.

**Tech stack:** Python 3.12, POSIX file descriptors (`O_NOFOLLOW`, `O_DIRECTORY`, `dir_fd`), `tarfile`, `hashlib`, `json`, `kubernetes` 36.0.3, pytest, TLA+/TLC.

## Evidence

- `workspace/export.py:41-70` applies only staged files. It has no deletion path: a remote deletion never removes the local seeded file. `workspace/export.py:62-65` joins the target path from `plan.workspace` and the member parts, `:90` uses the suffix filter `plan.workspace.endswith(normalized)`, and `:104-110` `_same` compares only bytes, so a mode-only change is invisible.
- `workspace/policy.py:80-92` `is_export_path` is a lexical prefix test. A baseline entry containing `..` or an interior `.` can pass it; the baseline loader must canonicalize and reject such paths before any deletion.
- `workspace/export.py:112-127` writes through `tempfile.mkstemp` and `os.replace` by path. An ancestor symlink is followed. There is no `O_NOFOLLOW`, no `dir_fd`, and no staging cleanup on a non-`BackendExecutionError`.
- `workspace/archive.py:72` uses `os.path.isfile(full)`, which follows a symlink-to-file; `tarfile.add` then stores the symlink. A seeded symlink can exist, but the current code has no representation of its target.
- `workspace/archive.py:116-125` builds the seed tar and returns only a byte stream. Nothing records which bytes were seeded, so a local edit made after seeding is indistinguishable from the seeded content.
- `workspace/transfer.py:64-87` returns `ExportArchive(stream, entries=(), size_bytes=...)` even when the remote `tar` failed. `session.py:416-420` treats `size_bytes == 0` as success and records `export_completed`. Plan 098 owns the exit-status, readiness, binary, and inventory work; this plan builds on it.
- `workspace/transfer.py:74-75` runs `tar -c -C <mount> .`. The target transfer image is Linux GNU tar; the expected shape is a `./` root member and `./`-prefixed names. The local probe on this machine (BSD tar) emitted a `.` root member plus AppleDouble `._` members, so tests must use GNU-shaped members and the kind probe runs on Linux.
- `cluster/gateway.py:87-93` `PvcState` has no `uid`; `:348-358` `_pvc_state` reads no `metadata.uid`. A recreated PVC with the same name is indistinguishable from the original claim.
- `recovery.py:39-65` `LedgerEntry` has no `pvc_uid` and no durable `adopted` flag. `LedgerEntry.from_json` fills missing fields with defaults, so both fields must default to empty or false.
- `session.py:468` clears the ledger after cleanup. `recovery.py:229` clears the ledger after reap. Neither removes a baseline, so a normal close or CLI reap would leave an orphan baseline that reset cannot find.
- `session.py:423-424` records `export_completed` and persists the ledger immediately after `apply`; there is no final fence after the deletion pass. Plan 097 moves the fence; this plan places the record after it.
- `cli.py:199-208` `_preserved` loads and verifies the ledger without a Lease; `:218-242` exports without a baseline; `:260-302` reset scans only the ledger. Plan 097 adds the Lease and heartbeat; this plan adds the baseline.
- `workspace/policy.py:61-78` excludes `.git` only at the root and prefix; `:80-92` `is_export_path` defines the writable roots. A nested `.git` file and a path outside `write_paths` need explicit deletion checks.
- `src/fabriek/plugin/contract.py:227-231` `ExportReport` has exactly `exported` and `detail`. The public contract must not grow deletion fields.
- Plan 098 is now APPROVED with the simplification: safe transfer, exact seed capture, symlink containment, mode preservation, binary and exit status, readiness, and remote inventory reporting. It removes the old `workspace/baseline.py`, local deletion, and `ExportReport` growth. This plan builds on that revision; 098 owns the typed inventory, this plan owns the durable baseline and deletion pass.

## Files

**Create:**
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/baseline.py` (`BaselineClaim`, `Baseline`, `BaselineEntry`, `BaselineHeader`, `BaselineStatus`, `SeedBaselineStore`). Plan 098 now owns `SeedArchive` and `SeedEntry` in `workspace/archive.py` and does not create `baseline.py`; this plan converts from `SeedEntry`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/deletion.py` (`delete_absent`, `PathNote`, `MirrorReport`). `PathNote` and `MirrorReport` live here so `export.py` can import them without a cycle. `delete_absent` is the only deletion entry point. `DeletionCandidate` is removed; it had no design.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/safefs.py` is created by plan 098 with the write primitives (`open_root`, `open_dir_at`, `stat_at`, `open_file_at`, `create_file_at`, `mkdir_at`, `replace_at`). This plan modifies it and adds `readlink_at` and `unlink_at`; it does not create the file. If 098 lands the helpers inline in `export.py` instead, 100 moves them into `safefs.py` without behavior change and records the deviation.
- `tests/test_unit15_baseline.py`.
- `tests/test_unit15_local_deletion.py`.
- `tests/tla/LocalDeletion.tla`.
- `tests/tla/LocalDeletion.cfg`.

**Modify:**
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/export.py` (`apply` signature takes the baseline and fence; `plan(workspace, policy, state_dir=...)` and `ExportPlan.state_dir`; uses `safefs`; writes then deletes; returns `MirrorReport`; staging cleanup in `finally`).
- No `workspace/archive.py` change: 098's `SeedEntry` already carries `path`, `kind`, `mode`, `size`, `sha256`, and `link_target`; 100 consumes it. If 098's revision lacks `kind` or `link_target`, 100 extends `SeedEntry` there and records the deviation.
- No `workspace/transfer.py` change: 098 owns `ExportArchive(stream, members, valid, size_bytes)` and the single structural parse; this plan consumes them. `ExportArchive.stream` must be positioned at offset 0 when returned.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cluster/gateway.py` (`PvcState.uid`; `_pvc_state` reads `metadata.uid`).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/recovery.py` (`LedgerEntry.pvc_uid`; `LedgerEntry.adopted: bool = False`, which 098 adds and 100 owns the assignment; `OrphanReport.warnings`; `OrphanReaper` takes a required baseline store, clears it after the ledger, and reports a warning on failure; a read-only known-name helper for orphan pruning; before every `delete_pvc`, fetch the live PVC and compare `metadata.uid` to `entry.pvc_uid`; a mismatch preserves the PVC and records a warning/refusal). The required store updates the construction sites at `session.py:91` and `cli.py:237`, `cli.py:253`, `cli.py:297`, plus the test sites at `tests/test_unit15_recovery_cleanup.py:119` and `:159`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cleanup.py` (before `_delete_pvc`, fetch the live PVC and compare `metadata.uid` to `entry.pvc_uid`; a mismatch preserves the PVC and raises a clear refusal; close/abandon/reset all share the check).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/session.py` (initialize `self._adopted = False` and `self._baselines = SeedBaselineStore(open_request.state_dir)`; baseline `begin` before seed and `complete`/`fail` around it; `_adopt_prior` persists `adopted=True` and the live `pvc_uid` immediately after adoption, before any risky prepare step; baseline load, refusal, and adopted-empty creation in `_do_export`; `_do_export` uses 097's `fence()` not `_check_lease()`, refuses a missing ledger explicitly, and emits one `export_note` per `PathNote`; final fence before `record_export_completed`, and a final-fence failure emits `export_partial` with the complete report; clear the baseline after the ledger on close only when resources were deleted; before close deletes the PVC, compare the live UID to `entry.pvc_uid`).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cli.py` (baseline load, refusal, and adopted-empty creation; report printing; `LeaseLostError` partial report; export takes the `LocalWorkspaceGuard` around apply/delete; reset prunes orphan baselines before any cluster open; `list_orphans` prints the baseline status; before export/abandon/reset delete a PVC, compare the live UID to `entry.pvc_uid`).
- No `errors.py` change: 097 is APPROVED and already defines `LeaseLostError` (with an opaque `partial: object | None`) and `LeaseConflictError` in `errors.py`. 100 type-narrows `partial` to `MirrorReport` where it raises, and imports the existing classes. If 097 lands without `partial`, 100 adds only that attribute and records the deviation; if 097 places `LeaseLostError` in `concurrency/lease.py`, 100 imports it there.
- `tests/support/unit15_fake_gateway.py` (`PvcState.uid` on create and size patch; the default export archive becomes a valid empty tar, not `b""`; a helper that builds a GNU-shaped export tar; a switch that makes the next `exec_stream` fail or return a chosen stream, including a `valid=False` archive).
- `tests/test_unit15_export.py` (new `ExportArchive` and `apply` signatures; baseline fixture; staging directory on the workspace filesystem; deletion matrix moves to the new deletion test).
- `tests/test_unit15_export_safety.py` (098's file; replace `ExportApplyReport` assertions with `MirrorReport`; replace `apply(..., seed=None, fence=None)` with `apply(..., baseline, fence)`; invert the `gone.txt` "left on disk" assertion to deleted; remove `absent_available`; keep the write, no-follow, mode, and staging assertions).
- `tests/test_unit15_transfer.py` (valid empty tar, truncated tar, member overlap, root member, typed members; if `open_seed_stream` is removed, switch its callers to `build_seed`).
- `tests/test_unit15_session.py` (baseline lifecycle, refusal, final fence, close cleanup, per-path `export_note` lines, missing-ledger refusal).
- `tests/test_unit15_session_wiring.py` (session construction with the baseline store; `_do_prepare` begin/promote; `_do_export` fence and final fence; close clears or keeps the baseline).
- `tests/test_unit15_cli.py` (refusal message, adopted-empty export, report lines, reset orphan prune before cluster open, export local guard, partial Lease loss).
- `tests/test_unit15_adoption.py` (baseline from the prior session is found and used; no re-seed).
- `tests/test_unit15_recovery_cleanup.py` (`PvcState.uid`, reaper baseline clear, warning on clear failure).
- `tests/test_unit15_workspace.py` (`RunVolume.state` is display-only; `get_pvc` is the UID authority; reset/abandon order).
- `tests/test_unit15_gateway.py` (`PvcState.uid` mapping; 097 and 098 own the base file).
- `tests/test_unit15_conformance.py` (session export contract with the local report; no public field added).
- `tests/test_unit15_concurrency_faults.py` (fence loss during deletion leaves no `export_completed` and reports the partial pass).
- `tests/test_unit15_docs.py` (README migration, state-dir alignment, accepted windows; CONCURRENCY).
- `plugins/fabriek-kubernetes/README.md` (operator migration steps, baseline location, state-dir alignment, deletion rules and accepted windows, GNU tar `transfer_image` requirement, POSIX-only/WSL2 note).
- `plugins/fabriek-kubernetes/CONCURRENCY.md` (local deletion runs under the run Lease; chunk bound; two accepted windows).
- `aidlc-docs/construction/unit-15/functional-design/business-rules.md` (BR-WS-11, BR-WS-12, BR-WS-18; add BR-WS-19: local export deletion is limited to a complete baseline, a valid remote inventory, and unchanged seeded files; edits, new files, directories, and special files are preserved).

**Delete:**
- The `workspace.endswith(normalized)` suffix filter in `workspace/export.py:90`.
- The `size_bytes == 0` success branches at `session.py:416-420` and `cli.py:229`.
- The path-based target join in `workspace/export.py:62-65` and the `mkstemp` replacement in `:112-127`.
- The `entries=()` argument at the `workspace/transfer.py:86` call site.
- `WorkspaceArchive.open_seed_stream` if `build_seed` replaces every caller.

**Read (context only):**
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/policy.py` (`write_paths`, `exclude_paths`, `state_dir`).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/volume.py` (`RunVolume.state`, `ensure`).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/lease.py` and `maintenance.py` (097's fence and `LeaseLostError`).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/identity.py` (`ResourceIdentity`).
- `src/fabriek/core/workspace_policy.py:89-142` (`state_dir` is the same value as `BackendOpenRequest.state_dir`).
- `src/fabriek/plugin/contract.py:220-231` (`ExportRequest`, `ExportReport`).

## Design

### 1. Baseline identity and storage

`SeedBaselineStore(state_dir)` owns `<state_dir>/fabriek-kubernetes/baselines/<sha256(run_id)>/<sha256(session)>.json`. Hashing both components removes any path-traversal or length problem. The run directory is the unit of `clear`; the session file is the unit of load.

`BaselineClaim` is the identity of the claim. `run` and `session` are the ledger's recorded claim values. `pvc_uid` is the live claim UID read by `get_pvc` under the Lease at baseline begin and at export; it is not taken from `RunVolume.state.uid`, which can be stale. The header's `pvc_uid` is compared to the live UID.

```text
run, session, entry, namespace, cluster_id, settings_hash,
workspace (realpath), pvc_name, pvc_uid
```

`Baseline` is the loaded record: a `BaselineHeader` plus a tuple of `BaselineEntry`. `BaselineHeader` records the claim plus `schema_version`, `status`, `origin`, `archive_sha256`, `archive_size`, `created_at`, `updated_at`, and `error`. `origin` is `seed` for an exact capture and `adopted` for the empty record described in section 5. A `seed` header has a non-empty `archive_sha256` and a positive `archive_size`; an `adopted` header has an empty `archive_sha256`, `archive_size` of 0, and an empty entry tuple. Adoption itself is a ledger fact; the baseline does not copy `LedgerEntry.adopted`, so a run seeded fresh and later adopted still matches its original seed baseline.

`BaselineEntry` records `path`, `kind` (`file` or `symlink`), `mode` (`stat.S_IMODE` from the archive member), `size`, `sha256`, and `link_target`. For a regular file the digest covers the exact bytes put in the seed tar; for a symlink the target string is the member's `linkname` and `sha256` is empty. `SeedEntry` from 098 is the source; this plan defines its own `BaselineEntry` and converts, and it adds `kind` and `link_target` to `SeedEntry` if 098's revision does not carry them.

`SeedBaselineStore.begin(seed, claim)` writes `pending` with the archive digest, archive size, and entries before the transfer starts. `complete(seed, claim)` writes `complete` only after `transfer.seed` returns a zero exit status and closed stdin. `fail(seed, claim, error)` writes `failed` with the error text. `adopt_empty(claim)` writes a `complete` record with `origin=adopted`, an empty digest, size 0, and no entries; it does not pass through `complete`'s seed-exit guard because there is no seed. Writes are atomic: `mkstemp` in the run directory, `json.dump`, `flush`, `os.fsync`, `os.replace`, file mode 0600. A power loss after `os.replace` but before the directory entry is durable leaves the file missing, which is a refusal, never a wrong deletion.

`load(run, session, claim)`:

1. A missing file returns `BaselineStatus.MISSING`, not an exception.
2. The session file is opened with `O_NOFOLLOW` and `lstat` must show a regular file. A symlink, a non-regular file, invalid JSON, an unknown schema, or a missing required field raises `BackendConfigurationError("seed baseline for run {run!r} is corrupt: {reason}")`.
3. `run`, `session`, `entry`, `namespace`, `cluster_id`, `settings_hash`, and `workspace` (realpath) must equal the claim. `pvc_name` and `pvc_uid` must equal the claim. A mismatch raises `BackendConfigurationError("seed baseline for run {run!r} is foreign: {field} differs")`.
4. Every `BaselineEntry.path` is validated before use. The same canonicalizer as 098 (`normalize_member`) must return the stored path unchanged; a path that is absolute, contains a drive prefix, NUL, a `..` segment, an interior `.` segment, or a duplicate canonical path raises `BackendConfigurationError("seed baseline for run {run!r} is corrupt: invalid path {path!r}")`. The deletion pass re-checks containment immediately before `unlink_at` through the opened directory fds; `..` is never opened as an ancestor.
5. `origin=seed` requires a non-empty `archive_sha256` and a positive `archive_size`; `origin=adopted` requires an empty `archive_sha256`, zero `archive_size`, and zero entries. Any other combination is corrupt.
6. `pending` and `failed` are returned as statuses; the caller refuses them.
7. `complete` is returned for use.

`begin` refuses to replace a `complete` record with `pending`; `fail` refuses to replace a `complete` record with `failed`. A prepare try/except that covers a post-`complete` annotation write must not quarantine a valid seed. A direct call to `begin`/`fail` on a `complete` record raises `BackendConfigurationError("seed baseline for run {run!r} is already complete")`.

`begin`, `complete`, `fail`, and `adopt_empty` all require a non-empty `pvc_uid`; an empty UID raises `BackendConfigurationError("the claim {pvc_name!r} has no UID; refusing to record a seed baseline")`. A gateway that cannot supply a UID fails loudly instead of weakening the identity.

`SeedBaselineStore` also has `status(run, session)` for `list_orphans`: it returns the stored status, `MISSING`, or `corrupt` without identity verification and without raising. The mutating paths always use `load` with the full claim. `SeedBaselineStore.prune_orphans(ledger_dir)` removes only hashed run directories with no `<sha256(run)>.json` ledger; reset calls it after processing entries.

`PvcState` gains `uid: str = ""`; `_pvc_state` reads `obj.metadata.uid`. `LedgerEntry` gains `pvc_uid: str = ""`. At baseline begin and export, 100 calls `get_pvc` under the Lease and uses that live UID as the claim UID. `_persist_ledger` writes the live UID only when the ledger field is empty; it never overwrites a non-empty `pvc_uid` with a stale `RunVolume.state.uid`. A non-empty ledger UID that differs from the live PVC UID refuses the export before any local mutation; an empty legacy ledger UID is allowed only if the baseline header matches the live UID. `RunVolume.state` may carry a UID for display, but it is not the authority.

### 2. Baseline lifecycle and crash windows

- Fresh prepare: `volume.ensure` first (PVC exists and the UID is known), ledger saved with `prepared=False` (097), seed snapshot built, `begin` writes `pending`, `transfer.seed` streams the same bytes, `complete` writes `complete`, the PVC is marked prepared, the ledger is saved with `prepared=True`.
- Crash after `complete` and before `prepared=True`: 097's prepare finds `prepared=False` and a `complete` baseline for this claim and promotes the PVC without re-seeding. This plan supplies the baseline check.
- Crash after `begin` and before the transfer: the baseline is `pending`; the next prepare quarantines the PVC. The PVC holds no seeded data, so reset is safe.
- Seed failure: `fail` writes `failed`, 097 marks the PVC quarantine and saves `prepared=False`, and prepare raises. Export refuses the failed baseline; only reset deletes the quarantined PVC.
- Missing baseline with `ledger.adopted=False`: export refuses with the message in section 9. No remote exec and no local write.
- Missing baseline with `ledger.adopted=True`: export calls `adopt_empty(claim)` and proceeds in apply-only mode. The empty record is durable so later exports behave the same way. This is the one-time adoption path for an adopted claim.
- Corrupt or foreign baseline: export raises before any remote exec or local write.
- Pending or failed baseline: export raises; no remote exec or local write.
- Orphan baseline after close or CLI reap: every path that clears the ledger also clears the baseline. Session close calls `baselines.clear` after `ledger.clear` only when cleanup deleted the resource set. `OrphanReaper` takes the required `SeedBaselineStore`, calls `baselines.clear` after `ledger.clear`, and records a clear failure in `OrphanReport.warnings`; the caller prints or logs the warning. The reaper has no session log of its own. A warning is not a cleanup failure. The construction sites are `session.py:91` and `cli.py:237`, `cli.py:253`, `cli.py:297`; the test sites are `tests/test_unit15_recovery_cleanup.py:119` and `:159`. `reset` calls `prune_orphans` after processing entries; it removes any baseline run directory with no ledger file and prints each pruned hash.
- Reset and abandon: resources (PVC), then ledger, then baseline. If the PVC delete fails, the baseline stays. `reset --run` with no ledger but an existing baseline clears the baseline and prints `reset orphan baseline for run ...` before any cluster open; it does not need a reachable cluster. Full `reset` also calls `prune_orphans` before opening the cluster, so an orphan-only baseline is pruned even when the cluster is unreachable. With neither ledger nor baseline it keeps the existing `no recovery ledger` error. A reset with a ledger or resources opens the cluster as before.
- PVC UID on every delete: before `OrphanReaper.reap`, `CleanupCoordinator._delete_pvc`, or a reset deletes a PVC, it fetches the live PVC and compares `metadata.uid` with `entry.pvc_uid`. A missing live PVC is a no-op. A live UID that differs from a non-empty ledger UID preserves the PVC and raises `BackendConfigurationError("the PVC {name!r} was recreated with UID {live}; refusing to delete it for run {run!r}")`; reset reports the refusal as a failed entry. Export/abandon/reset share the same check, so a same-name recreated PVC cannot be deleted by any path.
- `workspace_retention=keep`: cleanup preserves the PVC, so the baseline stays.

### 3. Remote archive inventory

`WorkspaceTransfer.export` performs the single validated parse and returns `ExportArchive(stream, members, valid, size_bytes)`. Plan 098 must use exactly these fields and remove the old `entries` field; 100 does not redefine the archive type. `ExportArchive.stream` must be positioned at offset 0 when returned, independent of the parse cursor; `ExportMirror.apply` seeks it to 0 before extraction. `ExportMirror.apply` consumes `archive.members` for `present`; it never rebuilds `present` from an extraction pass and never falls back to an empty tuple. `ExportMirror.apply` refuses `archive.valid is not True` with `BackendExecutionError("remote export archive is invalid; refusing to apply or delete")` before any local write or delete.

The parse rules:

- A zero-byte stream is invalid. A non-zero stream that `tarfile` cannot parse is invalid. A non-zero exit code, a missing return code, or a readiness failure is a `BackendExecutionError` from 098 before the parse.
- Normalize every member name: replace backslashes, strip repeated leading `./`, drop empty and `.` segments, collapse repeated slashes, strip trailing `/`, reject absolute paths, drive prefixes, NUL, and `..` segments. `"."`, `"./"`, and `""` are the root member: skip them and keep `valid=True`. A tar containing only the root member is a valid empty inventory, not an empty archive. `src/./app.py` normalizes to `src/app.py`; it is present, never a deletion candidate.
- Typed members: `file`, `dir`, `symlink`, `fifo`, `device`, `other`. `present` includes every type, so a remote directory, symlink, FIFO, or device at a seeded path counts as present. Only regular files are extracted for writes; the other types are never written by this plugin.
- Structural check: compute `end = max(member.offset_data + member.size for members, default=0)`, `marker_start = ceil(end / 512) * 512`, require `len(data) >= marker_start + 1024`, and require every byte from `marker_start` to the end to be zero. This rejects a tar whose last member claims data inside the zero padding, a tar cut at a member boundary, trailing garbage, and a stream with no end-of-archive marker. A tar written without the two zero blocks is invalid; the transfer pod runs GNU tar, which always writes them.
- A valid stream with zero non-root members is allowed. All baseline paths are then absent from the remote inventory, which is the correct mirror of an empty remote workspace.

The `./` root member is normalized away before `present` is built. `valid` is a discriminator on parse and structure, not on member count. A truncated tar that happens to parse as a shorter archive is rejected by the structural check. `ExportArchive.size_bytes` remains `len(data)` for the transfer log and the CLI report; validity never uses `size_bytes == 0`.

### 4. Deletion rule

A baseline path is a deletion candidate only when all of these hold:

0. The remote archive has `valid is True`; `ExportMirror.apply` refuses an invalid archive before this pass.
1. The baseline status is `complete` and the claim header matches.
2. `entry.kind` is `file` or `symlink`.
3. The path is absent from `present`.
4. The path is canonical and every baseline entry path passed the load validation. No component is `.` or `..`; no path is absolute, drive-prefixed, or NUL.
5. `policy.is_export_path(path)` is true and `policy.is_excluded(path)` is false.
6. No component of the path is exactly `.git`.
7. The path is not inside the plugin state directory. Compare `os.path.join(workspace_real, *parts)` against `os.path.realpath(state_dir)` with `os.path.commonpath`; the check runs again immediately before `unlink_at`.
8. The local leaf exists and its kind matches the baseline. A regular file must match `size`, `sha256`, and `S_IMODE & 0o777`. A symlink must match `os.readlink` exactly.
9. Every ancestor is a real directory reached through `O_NOFOLLOW | O_DIRECTORY`; no ancestor may be a symlink.

Everything else is preserved and reported:

- A local edit (different size or digest) is preserved as `modified`.
- A permission-bit change is preserved as `mode`.
- A new local file that is not in the baseline is never touched.
- A directory, FIFO, socket, device, or other special type at a seeded path is preserved as `not a regular file`.
- A symlink whose target changed is preserved as `retargeted`; a symlink that replaced a regular file, or a regular file that replaced a symlink, is preserved as `kind changed`.
- A path outside `write_paths`, an excluded path, any `.git` component, and any path inside `state_dir` are skipped as `not deletable`.
- A missing local leaf is a no-op, because a previous export already deleted it.
- An unreadable local file (`0000`, `0111`, or an ACL denial) is preserved as `unreadable`; the pass never raises for it.

Deletion never recurses. A baseline path that is now a directory is preserved with its entire subtree untouched. A remote member of any type at the path counts as present. A remote path that conflicts with a local file (for example remote `P/child` while local `P` is a file) fails the write before the deletion pass starts, so no deletion happens.

### 5. No-follow filesystem primitives

`workspace/safefs.py` provides the only path used for workspace writes and deletion. Plan 098 creates `safefs.py` with the write primitives and keeps its write behavior and tests unchanged; this plan adds the deletion direction and the `readlink_at` and `unlink_at` primitives:

```text
open_root(path)                      O_RDONLY | O_DIRECTORY | O_NOFOLLOW
open_dir_at(dir_fd, name)            O_RDONLY | O_DIRECTORY | O_NOFOLLOW
stat_at(dir_fd, name)                os.stat(..., dir_fd=..., follow_symlinks=False)
readlink_at(dir_fd, name)            os.readlink(..., dir_fd=...)
open_file_at(dir_fd, name)           O_RDONLY | O_NOFOLLOW
create_file_at(dir_fd, name)         O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600
mkdir_at(dir_fd, name)               os.mkdir(..., dir_fd=...)
replace_at(src_fd, src, dst_fd, dst) os.replace(..., src_dir_fd=..., dst_dir_fd=...)
unlink_at(dir_fd, name)              os.unlink(..., dir_fd=...)
```

The workspace root is `os.path.realpath(workspace)` opened once. Each path component is opened with `open_dir_at`; a failure to open an ancestor is a preserve or skip, never a fallback to a path-based call. The leaf is never opened for a FIFO or device.

`ExportMirror.plan(workspace, policy, state_dir=...)` records `state_dir` in `ExportPlan` for the state-dir exclusion and creates the staging directory under the workspace root (`.fabriek-staging-<uuid>`, mode 0700) so `os.replace` never crosses filesystems. It is opened with `open_root`, excluded from `policy` and from every export archive, and removed in `finally`. A caller-provided `staging_dir` must be on the same filesystem as the workspace; `EXDEV` is a hard error, never a silent path-based fallback. Staging extraction uses `mkdir_at` and `create_file_at`; no `os.makedirs` or path-based `open`. Staging files are written through the fd. The final write uses `os.fchmod(fd, safe_mode)` then `replace_at(staging_fd, name, target_fd, name)`. `os.replace` replaces the target name itself, so a leaf symlink is replaced, never followed. Extraction validates every member with the section 3 normalizer and the `validate_member` containment check before any staging write. Staging cleanup is in a `finally` around extraction, writes, deletion, and fence handling; a cleanup failure is logged and does not mask the primary error.

When the target parent directory is missing, the write path creates each missing directory with `mkdir_at` under `open_dir_at`, no-follow, before `create_file_at` or `replace_at`; it never calls `os.makedirs`. Deletion uses the same primitives: `open_root(workspace_real)`, `open_dir_at` for each parent, `stat_at`/`readlink_at`/`open_file_at` at the leaf, and `unlink_at` for the delete. A swapped ancestor symlink is rejected by `O_NOFOLLOW` and reported as preserved. A leaf symlink is read with `readlink_at` and unlinked by name; its target is never resolved or touched, so an unchanged seeded symlink whose target points outside the workspace is safe to unlink. A swapped leaf (a different target or a different kind) is preserved. The final `stat_at` or `readlink_at` call for a candidate is immediately followed by `unlink_at` in the same iteration; `delete_absent` never stats a batch first and unlinks later. The test instruments `safefs` to assert that call order. The write path never follows a leaf symlink either: `replace_at` replaces the target name itself.

### 6. Modes and idempotence

`BaselineEntry.mode` is the archive member's `S_IMODE`. The safe mode used for writes is `mode & 0o777`: setuid, setgid, and sticky are stripped; read-only, executable, and group and other bits are preserved.

For a write, `_same` uses 098's contract exactly: the target must be a regular file by `lstat`, the target's `stat_at` mode must equal the member's safe mode, the target's size must equal the member's size, and the target's digest read through `O_NOFOLLOW` must equal the remote member's digest (the staged sha256). It never compares the staging digest with the remote digest as if they were independent, and it never reads the staging file's mode: staging is created 0600 and only `fchmod`ed at the final write, so a staging-mode comparison would rewrite every 0644/0755 file. A mode-only change is a write. A `0000` or `0111` staging file is written through its fd and then `fchmod`ed; `os.replace` does not need read permission on the old target. A `0000` or `0111` local target makes the target read fail with `OSError`, so `_same` returns `False` and the write replaces it. `_same` never raises for an unreadable file.

For deletion, the mode comparison uses `S_IMODE(local) & 0o777` against `entry.mode & 0o777`. A special-bit-only change is ignored; a read-only or executable change is detected and preserved. A `0000` or `0111` local file cannot be read, so it is preserved.

The second export of an unchanged workspace with readable modes returns `MirrorReport.exported=False` with no writes and no deletes: present paths compare equal, absent paths are already gone, and new local files are outside the baseline. A `0000` or `0111` target is the documented exception: `_same` cannot read it, so it is rewritten and the second export reports `exported=True`, matching 098's approved test. A deletion-only export returns `exported=True` because the local workspace changed.

### 7. Report and public contract

`workspace/deletion.py` defines the plugin-local report; `workspace/export.py` imports it and returns it:

```text
PathNote(path: str, reason: str)
MirrorReport(exported: bool, wrote: int, deleted: int,
             preserved: tuple[PathNote, ...], skipped: tuple[PathNote, ...],
             complete: bool, detail: str)
```

`delete_absent(*, workspace_real: str, state_dir: str, policy: WorkspacePolicy, baseline: Baseline, present: frozenset[str], fence: Callable[[], None], notes: list[PathNote]) -> int` is the only deletion entry point. It returns the deleted count and appends one `PathNote` per preserved or skipped path. `DeletionPass` is removed as a type.

`exported` is true when `wrote` or `deleted` is non-zero. `wrote` and `deleted` are counts; `preserved` and `skipped` carry one `PathNote` per path with its reason. `complete` is false only when a fence loss stops the pass. `detail` is `"wrote=N deleted=N preserved=N skipped=N"`. The CLI prints the counts and one line per preserved or skipped path with its reason. The session returns the public `ExportReport(exported=report.exported, detail=report.detail)` and emits one `export_note` log line per `PathNote`, plus `export_complete` or `export_partial` with the counts. No field is added to `fabriek.plugin.ExportReport`.

On a fence loss, `delete_absent` stops before the next chunk, sets `complete=False`, attaches the report so far to `LeaseLostError.partial`, and re-raises. A final fence failure after a complete pass also emits `export_partial` with the complete report before re-raising, so the report is never dropped. `errors.py` does not import the workspace package at runtime; `partial` uses a `TYPE_CHECKING` forward reference to `MirrorReport`. The session emits `export_partial` and never calls `record_export_completed`. The CLI catches `LeaseLostError`, prints `FAIL: {error}` and the partial counts, and returns 1. No success line follows a `FAIL:` line.

### 8. Session and CLI lifecycle

Session `_do_export`:

1. `fence()` (097's live check, not the removed start-of-call `_check_lease`).
2. Load the ledger entry for `self._resource_identity.run`. If it is `None`, raise `BackendConfigurationError("no recovery ledger for run {run!r}; refusing to export")` before dereferencing `entry`.
3. Fetch the live PVC; require it exists and has a UID. Compare `entry.pvc_uid` when non-empty.
4. Build `BaselineClaim`; `SeedBaselineStore.load` under the Lease validates identity and every entry path.
5. Missing and `entry.adopted`: call `adopt_empty(claim)`. Missing and not adopted: raise the exact refusal. Pending, failed, corrupt, or foreign: raise.
6. `transfer.export` (098 readiness, binary, exit status, inventory). Refuse `archive.valid is not True`.
7. `mirror.plan(workspace, policy, state_dir=open_request.state_dir)`.
8. `mirror.apply(archive, plan, policy, baseline, fence)`; apply itself refuses an invalid archive.
9. Final `fence()`. On failure, emit `export_partial` with the complete report, then re-raise.
10. `record_export_completed`, `_persist_ledger`, emit `export_complete` and the per-path `export_note` lines, return `ExportReport`.

The order in step 9 and 10 is the change from `session.py:423-424`: a fence failure after apply leaves the ledger without `export_completed`, so a later export re-runs and repairs the local mirror.

`_adopt_prior` sets `self._adopted = True` and immediately persists `entry.adopted = True` plus the live `pvc_uid`, before any risky prepare step (profile ensure, proxy, NetworkPolicy, or NetworkPolicy wait). This closes the window where a failure or crash between adoption and the final `_do_prepare` persist would leave `adopted=False` and make export refuse an adopted claim. Later `_persist_ledger` calls write `entry.adopted = entry.adopted or self._adopted`, so a lost-Lease reacquire that clears the in-memory flag cannot erase the durable adoption. The same rule applies to `pvc_uid`: preserve a non-empty ledger UID and never replace it with a stale in-memory value. The durable ledger, not the in-memory flag, distinguishes an adopted no-baseline run from a genuinely missing baseline.

Session `_do_close` keeps the baseline when cleanup preserves the resource set or `workspace_retention=keep`; it clears the baseline after `ledger.clear` when cleanup deleted the set. Before cleanup deletes the PVC, it compares the live `metadata.uid` with `entry.pvc_uid` and preserves a recreated same-name PVC. `_do_prepare` writes the baseline as described in section 2 and clears `_prepared` state on a lost-Lease reacquire exactly as 097 specifies; it never re-seeds.

CLI `export_workspace` uses the same loader with `--state-dir`. It acquires the Lease and heartbeat first (097), then acquires the `LocalWorkspaceGuard` for the workspace before any apply/delete, calls `load_verified`, fetches the PVC, loads the baseline, applies, calls the final fence, saves `export_completed`, releases the guard, and reaps. The local guard prevents a CLI export for run A from rewriting a checkout while a live session for run B holds the same workspace. `abandon_workspace` does not need a baseline; `reap` clears it after the PVC and ledger, and both compare the live PVC UID before deleting. `reset` reaps each entry, compares the live PVC UID before each delete, and then prunes orphan baselines; `reset --run` with no ledger and an orphan baseline prunes it before any cluster open. `list_orphans` prints the baseline status for each entry using a read-only status read that does not verify identity.

The session and CLI must use the same state directory. The session uses `open_request.state_dir`; the CLI uses `--state-dir` or the `~/.fabriek/state` default. A different directory is a missing baseline, which refuses export. README states this.

### 9. Compatibility and migration

A preserved run written before this plan has no baseline. Its ledger has `adopted=False` and no `pvc_uid`. Export refuses before any remote exec or local write with this exact session message (rendered for run `run-1` and state directory `/state`; the session has no plugin config path, so it names the state dir and the generic CLI; the CLI substitutes its own `--state-dir` and adds `--config` only when the operator supplied one):

```text
no seed baseline for run 'run-1'; this preserved run predates baseline capture. Export or abandon it with the plugin version that created it, or abandon it now with 'fabriek-kubernetes --state-dir /state workspace abandon --run run-1'. Abandon discards remote-only changes. Reset is refused until the run is exported or abandoned.
```

The operator actions, in order:

1. Preferred: before deploying this version, run `workspace export --run <id>` or `workspace abandon --run <id>` with the previous plugin for every preserved run. Export applies remote changes and removes the claim; abandon discards remote-only changes.
2. After upgrade: `workspace abandon --run <id>` is allowed without a baseline because it deletes the claim without exporting. `reset` stays refused until the run is exported or abandoned.
3. There is no one-time baseline adoption for a non-adopted pre-100 run. The local workspace cannot be proven to equal the seeded bytes, and adopting it would authorize deleting local edits later. This is a deliberate rejection.

This follows AGENTS.md's backward-compatibility rule: the tightening is explicit, the operator is told what to delete or recreate, and the old runs are named before deploy. README carries the same steps. An adopted pre-100 run (`ledger.adopted=True`) is handled by the empty adopted baseline and is not refused; it deletes nothing locally.

### 10. Rejected alternatives

- Deleting every local path absent from the remote inventory was rejected: it deletes new local files and edits.
- Deleting without a baseline was rejected: there is no way to know which local files were seeded.
- Adopting the current local workspace as a baseline for a non-adopted pre-100 run was rejected: it turns every existing local edit into a deletable seeded path.
- Deleting directories recursively was rejected: export owns files, not trees, and a directory may contain new local work.
- Following symlinks with `os.walk` or `os.path` was rejected: an ancestor swap escapes the workspace.
- Fencing only once before the whole pass was rejected: the pass can outlive the Lease; the chunk bound and the final fence limit the window.
- Treating an empty member list as an invalid archive was rejected: a valid empty tar is a real empty remote workspace. A zero-byte stream and a truncated stream are invalid.
- Adding deletion fields to `ExportReport` was rejected: the public contract does not change.
- A per-file chain of Lease reads was rejected as too slow; the accepted window is documented.
- A `deletion_chunk_size` setting was rejected: a module constant of 64 keeps the bound visible and testable without a new config surface.

## Concurrency model

**Actors:** run holder A, run holder B, and the operator or editor who can change a local file. The local deletion pass runs inside the session or CLI process that holds the run Lease.

**Shared state:** the run Lease (097), the baseline file, the local file content and mode, the remote inventory, and the `export_completed` ledger flag.

**Checks and windows:**

- The run Lease is the cross-machine authority. The deletion pass calls the 097 fence before each chunk of at most 64 paths and once after the last delete. It never claims atomicity.
- Window 1 (Lease loss): a holder can pass the fence, then lose the Lease, then execute up to 64 unlinks and the final fence. The fence is check-then-act, exactly the residual plan 097 accepts. A stale delete removes only a local file that was seeded, is absent from the remote inventory this holder read, and is unchanged against the baseline. The next holder can re-apply a remote file, but it cannot restore a local file that the remote no longer has. The plan does not claim no delete after loss.
- Window 2 (local edit): between the final `stat_at`/`readlink_at` and `unlink_at`, the user can save a new version. The run Lease does not lock the local filesystem. The final check is as close to the unlink as the code can place it, but the window remains. The plan does not claim no edited file is deleted.
- The local `LocalWorkspaceGuard` (097) prevents two plugin processes on the same machine from preparing the same workspace; CLI export takes the same guard around apply/delete, so it cannot rewrite a checkout held by a live session for another run. The guard does not coordinate an editor.

**Model:** `tests/tla/LocalDeletion.tla` and `.cfg`, a new committed model. It does not modify 097's `LeaseContention` model. It models `Acquire`, `Heartbeat`, `ExpireRun`, `Fence`, `Observe`, `UserEdit`, `Delete`, `CompleteExport`, and `ReleaseRun`; `Delete` requires a recorded fence and an observed seeded file but not a current holder or unexpired Lease, which is the modelled residual. `CompleteExport` requires the current holder, an unexpired Lease, and a matched fence epoch.

**Variables:** `runHolders`, `now`, `lossAt`, `exportCompleted`, `completionAt`, `fenced[c]`, `observed[c]`, `deletedBy[c]`, and `userEdited[c]` for each contender `c \in {A,B}`.

**Invariants:** `TypeOK`; `AtMostOneRunHolder` (`Cardinality(runHolders) <= 1`); `NoDeleteWithoutObservedFence` (`\A c \in {A,B}: deletedBy[c] => c \in fenced[c]`); `NoDeleteWithoutSeededObservation` (`\A c \in {A,B}: deletedBy[c] => observed[c] = ObservedSeeded`); `NoSuccessAfterActualLeaseLoss` (`exportCompleted => completionAt <= lossAt`). The per-actor form is required: a delete by A after B's fence or observation must not satisfy A's invariant.

**TLC result:** PASS for the per-actor gate module, run on 2026-12-10 in a scratch directory. `Model checking completed. No error has been found.` 13,695 states generated, 4,338 distinct states, depth 16, `CHECK_DEADLOCK FALSE`. A separate run with `NoDeleteAfterLoss` (`(\E c \in {A,B}: deletedBy[c]) => now <= lossAt`) and `NoEditedFileDeleted` (`(\E c \in {A,B}: deletedBy[c]) => deletedContent = Seeded`) found both violated, which confirms the model explores the two accepted windows. Neither invariant is claimed.

The committed `tests/tla/LocalDeletion.tla` is a Create deliverable; the gate ran the same module described above, not a file already in the repository. The dev agent authors the module from this section's variable, action, and invariant list, then re-runs TLC. The counts above are the expected result for identical content; if the committed module differs, its counts replace these and are recorded in the commit message or PR description.

**Scope limits:** the model abstracts the tar inventory, the baseline identity fields, the 64-path chunk, and the filesystem rename races into one observed content value and one delete action. Those details are unit-tested. The model proves mutual exclusion, that every modelled delete is preceded by an observed fence and a seeded observation, and that success is not recorded after a loss observed by the completing holder. It does not prove that no delete follows a loss, and it does not prove that a concurrent edit survives.

## Dead code to remove

The dev agent MUST run its own sweep, not only verify the entries below: for every removed symbol, grep for siblings of the same kind (call sites still passing the old `ExportArchive` fields, tests that build an empty archive, session tests that assert the zero-size success path, CLI tests that expect export without a baseline, docs that describe deletion as part of 098, and scripts that call `open_seed_stream`). This list is a floor, not the set.

- `workspace/export.py:90` suffix filter `plan.workspace.endswith(normalized)`.
- `session.py:416-420` and `cli.py:229` `size_bytes == 0` success branches.
- `workspace/export.py:112-127` path-based `mkstemp` and `os.replace`.
- `workspace/export.py:62-65` path-based target join.
- `workspace/transfer.py:86` `ExportArchive.entries=()` call-site argument.
- `workspace/export.py` `ExportApplyReport`, its `absent`/`absent_available` fields, and `apply(..., seed=None, fence=None)`. 100 replaces them with `MirrorReport` and `apply(..., baseline, fence)`.
- 098's `test_unit15_export_safety.py` assertions that a seeded path absent remotely is "left on disk"; 100 inverts them to deleted.
- `WorkspaceArchive.open_seed_stream` if `build_seed` replaces every caller.
- The `present` derivation from `_extract`; keep the regular-file write guard in `_extract`, because directories, symlinks, FIFOs, and devices are present but are never written as files.

Sweep terms: `entries=()`, `size_bytes == 0`, `workspace.endswith`, `mkstemp`, `os.path.join(plan.workspace`, `open_seed_stream`, `apply(archive, plan, policy)`, and `record_export_completed` call sites without a preceding fence.

## Assumptions

- Verified: `PvcState` has no `uid` and `_pvc_state` reads no `metadata.uid` (`cluster/gateway.py:87-93`, `:348-358`).
- Verified: `LedgerEntry` has no `pvc_uid` and no `adopted`; `from_json` fills missing fields with defaults (`recovery.py:39-65`).
- Verified: `ExportReport` has only `exported` and `detail` (`src/fabriek/plugin/contract.py:227-231`).
- Verified: `session.py:468` and `recovery.py:229` clear the ledger without any baseline cleanup.
- Verified: `session.py:423-424` records `export_completed` immediately after apply; 097 moves the fence to the mutation sites.
- Verified: `workspace/export.py` has no deletion path, uses a path-based write, and `_same` compares bytes only (`:41-127`).
- Verified: `workspace/archive.py:72` follows symlink-to-file; `open_seed_stream` returns only bytes (`:116-125`).
- Verified: `workspace/transfer.py:74-75` runs `tar -c -C <mount> .`; the local probe used BSD tar on macOS and emitted a `.` root member plus AppleDouble `._` members.
- Verified: `policy.is_export_path` and `is_excluded` define the writable roots and the existing exclusions (`workspace/policy.py:61-92`).
- Verified: `src/fabriek/core/workspace_policy.py:89-142` passes the same `state_dir` to the backend request and the policy.
- Verified: `os.mkdir`, `os.stat`, `os.replace`, and `os.unlink` accept `dir_fd` on this machine; `O_NOFOLLOW` and `O_DIRECTORY` work; a `0000` file raises `EACCES` on open; `shutil.rmtree` refuses a symlink; `tarfile` accepts a 1024-zero-byte empty archive and raises on a zero-byte stream.
- Requirement: every `BaselineEntry.path` is canonical, validated at load, and re-checked for containment immediately before `unlink_at`. A corrupt or hand-edited baseline cannot delete outside the workspace; it raises before any remote exec or local mutation.
- Verified: `V1ObjectMeta` has a `uid` attribute in the pinned Kubernetes client.
- Verified: the current fake gateway constructs `PvcState` without a UID and must be updated (`tests/support/unit15_fake_gateway.py:142-167`).
- Requirement: the claim UID is always the live `get_pvc` UID read under the Lease at baseline begin and export. `RunVolume.state` may carry a UID for display, but it is never the authority and never overwrites a non-empty ledger UID. If `RunVolume.state` disappears, nothing in this plan breaks.
- Unverified: the transfer pod's Linux GNU tar emits a `./` root member, `./`-prefixed names, and two zero end-of-archive blocks. The local probe was BSD tar, which used `.`. The structural check is strict on purpose; the plugin README now requires a GNU tar transfer image, and the kind probe runs the configured `transfer_image`, not just a local Linux tar.
- Verified: 097 is APPROVED and defines `LeaseLostError` (with an opaque `partial: object | None`) and `LeaseConflictError` in `errors.py`, and lists both in its Files. 100 imports them and type-narrows `partial` where it raises; it adds no new error type.
- Verified: 098 is APPROVED and lands `workspace/archive.SeedArchive` with `SeedEntry(path, kind, mode, size, sha256, link_target)`, `ExportArchive(stream, members, valid, size_bytes)`, `LedgerEntry.adopted`, and `.git` exclusion at any depth in both the seed archive and the export tar. The old `entries` field is removed. 100 defines its own `BaselineEntry` in `workspace/baseline.py` and converts from `SeedEntry`.
- Verified: 098 creates `workspace/safefs.py` with the write primitives; 100 adds `readlink_at` and `unlink_at`. If 098 lands the helpers inline in `export.py`, 100 moves them without behavior change.
- Requirement: `ExportArchive.stream` is positioned at offset 0 when returned. A consumed cursor is a bug in 098, not a reason to re-parse or skip writes.
- Unverified: the target cluster's PVC `metadata.uid` is always populated. The baseline begin fails loudly if it is empty; the kind probe covers it.
- Accepted: the two windows in the concurrency model are real. The plan does not claim no delete after Lease loss and does not claim a concurrent local edit cannot be lost.
- Note: the Evidence line numbers are against commit `5baf5f4`, before 097 and 098 land. Plans 097 and 098 rewrite `_do_export`, `_do_prepare`, `_check_lease`, and the transfer modules. The dev agent must locate symbols by the sweep terms in Dead code to remove, not by the old line numbers alone.

## Tests

- `tests/test_unit15_baseline.py`: `begin`/`complete`/`fail` transitions; `begin` and `fail` refuse to downgrade a `complete` record; a symlinked session file raises; atomic write; missing returns `MISSING`; corrupt raises; foreign run, session, entry, namespace, cluster, settings, workspace, PVC name, and PVC UID each raise; entry paths `../x`, `src/../../x`, `/abs/path`, `C:\\x`, a NUL path, `src/./app.py`, and duplicate canonical paths each raise before any deletion; pending and failed are returned; adopted-empty creation with an empty digest, zero size, and zero entries; clear removes the run directory; clear refuses a symlinked run directory; `prune_orphans` removes only hashed directories with no ledger; a session string with `/` cannot escape the hashed path; the archive digest and entry digests equal the seeded bytes after a concurrent edit.
- `tests/test_unit15_local_deletion.py`: absent remote and unchanged file deletes; a remote file in a new target directory writes after `mkdir_at` creates it; present remote preserves; `src/./app.py` in the remote inventory normalizes to `src/app.py` and preserves; local edit preserves; mode-only change preserves; new local file untouched; directory, FIFO, and socket preserve; symlink unchanged deletes; an unchanged symlink whose target is an absolute path outside the workspace deletes the link and leaves the target untouched; retargeted symlink preserves; kind change preserves; a synthetic baseline containing `.git/HEAD` and `src/.git/config` preserves both at any depth, independent of 098's seed filter; `state_dir` preserves; outside `write_paths` preserves; `0000` and `0111` preserve without raising; valid empty inventory deletes all unchanged seeded files; a constructed `ExportArchive(valid=False, members=())` raises before any local write or delete; truncated tar raises before any local change; a member whose data overlaps the zero blocks is invalid; `./` root and `src/` normalize; typed members count as present; symlinked ancestor preserves and leaves the outside target untouched; leaf symlink swap preserves; a hook edits the leaf after the final `stat_at` and the test asserts the final `stat_at`/`readlink_at` call immediately precedes `unlink_at`; a 10-candidate pass calls the fence twice (once before the chunk and once after the last delete); a 130-candidate pass calls it four times (before each of three chunks and once after the last delete); fence loss mid-chunk reports the prefix, sets `complete=False`, and stops; second export with readable modes returns `exported=False`; a `0000` or `0111` target is rewritten and reports `exported=True`; staging cleanup on write, delete, and fence failures.
- `tests/test_unit15_transfer.py`: valid empty tar, zero-byte rejection, truncated rejection, member-overlap rejection, `./` and `.` root handling, trailing slash, symlink and FIFO inventory; no `entries=()`; the returned `stream` is at offset 0 and a changed remote file is actually written after the parse.
- `tests/test_unit15_session.py`: prepare writes pending before the transfer and complete after; transfer failure writes failed and the PVC is quarantined; crash after complete and before `prepared=True` promotes; missing non-adopted export raises the exact message with no `exec_stream`; a missing recovery ledger raises the explicit no-ledger refusal before dereferencing `entry`; adopted no-baseline export writes the empty baseline, deletes nothing, and records completion after the final fence; the session emits one `export_note` per `PathNote` and the count line; final fence failure emits `export_partial` with the complete report and leaves no `export_completed`; close clears the baseline only after cleanup deletes; retention keeps it; close refuses a PVC whose live UID differs from `entry.pvc_uid`.
- `tests/test_unit15_session_wiring.py`: the session constructs the baseline store from `open_request.state_dir`; `_do_prepare` begins, completes, promotes, and fails the baseline; `_do_export` uses the 097 fence, refuses an invalid archive, and emits `export_partial` on a final-fence failure; close clears or keeps the baseline.
- `tests/test_unit15_cli.py`: pre-100 refusal prints the session message with `--state-dir` and no fabricated `--config`, and leaves the PVC, ledger, and workspace unchanged; adopted no-baseline export succeeds with `deleted=0`; the report prints deleted, preserved, and skipped lines; `reset --run` with a baseline and no ledger clears it without opening a cluster; full `reset` prunes an orphan baseline before opening the cluster and succeeds offline; export takes the local workspace guard, and a second process/run holding the guard refuses instead of rewriting; `list_orphans` prints the baseline status; a `LeaseLostError` during deletion prints the partial report and no success line; export, abandon, and reset each refuse a same-name PVC with a new UID.
- `tests/test_unit15_adoption.py`: `_adopt_prior` persists `adopted=True` and the live `pvc_uid` immediately; a failure or crash between adoption and the final `_do_prepare` persist leaves `adopted=True`, so export does not refuse; a lost-Lease reacquire that clears `_adopted` does not rewrite the durable flag to false; a baseline written by the prior session is found through `ledger.session`; the adopting session's new ID does not hide it; the adopted export reconciles against it; no re-seed.
- `tests/test_unit15_recovery_cleanup.py`: reaper clears the baseline after the PVC and ledger; a clear failure is a `warnings` entry, not a failure; the CLI prints that warning; `PvcState.uid` survives create and size patch; every `OrphanReaper` construction passes a baseline store; a same-name PVC with a new UID is preserved by reaper, cleanup, and reset, and the refusal is reported; an absent PVC is a no-op.
- `tests/test_unit15_workspace.py`: `get_pvc` is the UID authority; a stale `RunVolume.state.uid` does not overwrite a non-empty ledger UID; a legacy ledger with an empty UID and a matching header proceeds; a mismatched live UID refuses; a PVC recreated with the same name and a new UID refuses.
- `tests/test_unit15_gateway.py`: `_pvc_state` maps `metadata.uid`; the fake preserves the UID on patch.
- `tests/test_unit15_conformance.py`: the session still returns the public `ExportReport`; assert `type(report) is ExportReport` and exactly `exported` and `detail`; the plugin-local report is logged, not returned; the fake gateway's default export archive is a valid empty tar, so conformance's export probe passes, while a separate zero-byte case still raises.
- `tests/test_unit15_concurrency_faults.py`: a fence failure during deletion stops the pass, preserves the ledger, and reports the prefix; a fence failure after apply but before completion leaves no `export_completed` and emits `export_partial` with the complete report; a final-fence failure never drops the report.
- `tests/test_unit15_docs.py`: README carries the migration steps, the state-dir rule, the baseline location, the deletion rules, the POSIX-only/WSL2 note, and the GNU tar `transfer_image` requirement; CONCURRENCY names the two accepted windows and the 64-path chunk; BR-WS-19 is defined and tested as the local-deletion rule.
- `tests/tla/LocalDeletion.tla` and `.cfg`: the committed model from the concurrency section.

## Verification plan

1. Focused pytest: `pytest tests/test_unit15_baseline.py tests/test_unit15_local_deletion.py tests/test_unit15_export.py tests/test_unit15_export_safety.py tests/test_unit15_transfer.py tests/test_unit15_session.py tests/test_unit15_cli.py tests/test_unit15_adoption.py tests/test_unit15_recovery_cleanup.py tests/test_unit15_workspace.py tests/test_unit15_gateway.py tests/test_unit15_conformance.py tests/test_unit15_concurrency_faults.py tests/test_unit15_docs.py -q`.
2. Full non-Docker: `pytest tests/ -m "not docker" -q`.
3. TLC: use the TLA+ tools jar from the environment (`TLA_TOOLS_JAR`, or the VS Code TLA+ extension's `tla2tools.jar`) and run `java -cp "$TLA_TOOLS_JAR" tlc2.TLC tests/tla/LocalDeletion.tla -config tests/tla/LocalDeletion.cfg -workers 14`; the per-actor module in the Concurrency model section passes at 13,695 generated, 4,338 distinct, depth 16. If the committed module differs, record the new counts. Re-run if a review fix changes the actors, guards, or invariants.
4. ASCII: `python3 tools/check_no_em_dash.py`, `tests/test_repo_ascii.py`, `git diff --check`.
5. Source scan: no `os.unlink(` without `dir_fd` in `workspace/deletion.py`; no `os.walk` in `workspace/deletion.py`; no path-based `os.makedirs`, `open(`, `os.replace(`, or `os.unlink(` in `workspace/export.py` or `workspace/deletion.py` outside `safefs.py`; no `os.path.join(plan.workspace` in `workspace/export.py`; no `entries=()`; no `size_bytes == 0`; every `record_export_completed` has a preceding `fence()`; `ExportReport` still has exactly two fields.
6. Kind probe when a cluster is available: run the configured `transfer_image`, not only a local Linux tar; confirm a real GNU tar capture with `./` root; a remote deletion removes the local unchanged file; a local edit survives; a symlinked ancestor is refused; a second export is a no-op; a crash between complete and prepared promotes; an adopted no-baseline export deletes nothing; a pre-100 run prints the exact refusal; the PVC UID matches.
7. POSIX note: the no-follow path requires `dir_fd` APIs. The plugin README states POSIX-only execution and points Windows users to WSL2; the plugin does not claim native Windows support.

## Out of scope

- Plan 097's Lease protocol, heartbeats, fence, prepare, quarantine, and TLA model; this plan assumes 097 landed.
- Plan 098's safe transfer, readiness, binary stream, exit status, seed capture, no-follow writes, and mode preservation; this plan assumes 098 landed.
- Plan 099's egress and proxy wiring.
- The v4 stdin EOF and protocol negotiation; 098 owns it.
- Remote-side deletion. The plugin never deletes a file inside the claim; it mirrors the remote to local.
- A one-time baseline adoption for a non-adopted pre-100 run.
- xattrs, ACLs, ownership, and sparse files.
- Per-file or whole-pass atomicity; the pass is chunked and the windows are accepted.
- Changing the public `fabriek.plugin` contract.
- Windows-native path handling.

## Sequencing

1. Sync the plugin branch with main so the checkpoint-thread-ID engine change is present.
2. Land plan 097: Lease, fence, gateway factory, heartbeats, prepare/quarantine, CLI ordering.
3. Land plan 098 (APPROVED): safe transfer, exact seed capture, symlink containment, mode preservation, binary and exit status, readiness, and remote inventory reporting. 098 owns `SeedArchive` and `SeedEntry` in `workspace/archive.py`, not `baseline.py`. Do not start 100 until 097 and 098 are on the branch.
4. Land this plan on top of 097 and 098: baseline store, inventory validation, deletion pass, session and CLI wiring, migration, TLA model. 097 lands its prepare-promotion logic against a fake complete-baseline lookup; 100 replaces the fake with `SeedBaselineStore` and adds the real crash-state test. 100 also replaces 098's `ExportApplyReport`/`apply(seed=...)` and inverts its `gone.txt` assertion, so 097 and 098 can land before 100 without a circular test dependency.
5. Plan 099 can land after 098 independently; it does not overlap this plan's files.
6. Run the focused tests, the full non-Docker suite, the TLC model, and the kind probe. Hand over. Do not merge without explicit instruction.

## Decisions (recorded ready)

1. The baseline records the exact seed archive digest, size, and per-member path, kind, mode, size, sha256, and symlink target.
2. The baseline identity is run, claim session, entry, namespace, cluster, settings hash, workspace realpath, PVC name, and PVC UID; adoption stays a ledger fact.
3. Baselines live under the plugin state directory in hashed run and session paths; writes are atomic with fsync and file mode 0600.
4. Status is `pending`, `complete`, or `failed`; `complete` requires a zero seed exit; pending and failed never authorize deletion.
5. A missing baseline refuses a non-adopted run with the exact message; an adopted run gets an empty `complete` baseline with `origin=adopted` and exports apply-only.
6. Pre-100 non-adopted preserved runs must be exported or abandoned with the previous plugin before upgrade, or abandoned after upgrade; no baseline adoption is offered for them.
7. One validated parse produces typed members and `valid`; the `./` and `.` root member is skipped; a structural end-of-archive check rejects truncation and member overlap; a valid empty inventory is allowed.
8. `present` includes every typed member; a remote directory, symlink, FIFO, or device counts as present.
9. Deletion candidates require `archive.valid is True`, a complete baseline, a canonical path absent from `present`, inside a writable root, not excluded, with no `.git` component, and outside `state_dir`; `apply` refuses an invalid archive before any mutation.
10. Local identity is size, sha256, and permission bits for a regular file, and the exact readlink target for a symlink; kind must match. Every baseline entry path is validated at load and re-checked for containment immediately before `unlink_at`.
11. Deletion never recurses and never follows a symlink; new local files, directories, FIFOs, sockets, devices, and other special types are preserved.
12. The check-to-unlink window is accepted; the final stat or readlink is immediately followed by the unlink in the same iteration, and the test asserts that call order; the run Lease does not lock the local filesystem.
13. The no-follow path uses directory fds, `O_NOFOLLOW|O_DIRECTORY`, `os.mkdir(dir_fd=...)`, `os.replace(src_dir_fd=..., dst_dir_fd=...)`, `unlink(dir_fd=...)`, and `O_CREAT|O_EXCL|O_NOFOLLOW`; staging is validated and cleaned in a `finally`.
14. Writes strip setuid, setgid, and sticky; `_same` uses 098's exact target `lstat`, mode, size, and `O_NOFOLLOW` digest comparison against the staged sha256, never the staging mode; `0000` and `0111` targets are rewritten, not fatal; a second unchanged export with readable modes returns `exported=False`, while a `0000`/`0111` target reports `exported=True`.
15. The plugin-local `MirrorReport` carries exported, wrote, deleted, preserved, skipped, complete, and detail; `delete_absent(...)` is the only deletion entry point; the public `ExportReport` does not change; the CLI prints the report and the session emits one `export_note` per path.
16. The pass fences before each 64-path chunk and once after the last delete; a fence loss stops the pass, attaches the partial report to `LeaseLostError`, and never records `export_completed`; a final-fence failure after a complete pass emits `export_partial` with the complete report before re-raising.
17. The baseline is cleared after the PVC and ledger on close, reap, reset, and abandon; it is kept when resources are preserved or retention is `keep`; reset prunes orphan baselines before any cluster open; every PVC delete compares the live `metadata.uid` to `entry.pvc_uid` and refuses a recreated same-name PVC.
18. The session and CLI load the baseline from the same state directory; the adopted lookup uses the ledger's session, not the new process session.
19. `PvcState.uid` and `LedgerEntry.pvc_uid` are added; the live `get_pvc` UID is the authority; an empty UID at baseline begin fails loudly; a live UID mismatch refuses export, abandon, cleanup, reaper, and reset; a stale `RunVolume.state.uid` never overwrites a non-empty ledger UID.
20. The `LocalDeletion` TLA model passes with the recorded invariants; no-delete-after-loss and no-edited-delete are deliberately not claimed.
21. `.git` is excluded at any depth from deletion; `state_dir` is excluded using the plugin state directory.
22. The public `fabriek.plugin` contract, including `ExportReport`, is unchanged.
23. `_adopt_prior` sets `_adopted=True` and immediately persists `adopted=True` and the live `pvc_uid` before any risky prepare step; later `_persist_ledger` writes `entry.adopted = entry.adopted or self._adopted` and preserves a non-empty `pvc_uid`, so an adopted no-baseline run stays distinguishable across a failure and a lost-Lease reacquire.
24. Every baseline entry path is canonicalized and validated at load; absolute, drive-prefixed, NUL, `..`, interior `.`, and duplicate paths are corrupt and raise before any remote exec or local mutation.
25. `ExportArchive.valid is True` is deletion condition 0; `ExportMirror.apply` refuses an invalid archive before any local write or delete.
26. Every PVC delete path (close, abandon, cleanup, reaper, reset) compares the live `metadata.uid` to `entry.pvc_uid` and refuses a recreated same-name PVC.
27. CLI export takes the `LocalWorkspaceGuard` around apply/delete, so a CLI export cannot rewrite a checkout held by another live session on the same machine.
28. The `LocalDeletion` model uses per-actor `fenced[c]`, `observed[c]`, and `deletedBy[c]`; TLC PASS at 13,695 generated, 4,338 distinct, depth 16.

## Review findings (recorded ready)

### Round 1 structure review

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| S1 | Important | `baseline.py` was listed as Create by both 098 and 100; `SeedBaseline`, `BaselineEntry`, and `BaselineStatus` overlapped; 100's `SeedBaseline` was listed but never described; 098's `SeedArchive` fate was unreconciled. | Plan 098's simplified revision now owns `SeedArchive` and `SeedEntry` in `workspace/archive.py`; it does not create `baseline.py`. Plan 100 owns `baseline.py` with `Baseline`, `BaselineEntry`, `BaselineHeader`, `BaselineStatus`, and `SeedBaselineStore`, and converts from `SeedEntry`. The Files entry, Design 1, and the Unverified assumption say this explicitly. |
| S2 | Minor | `OrphanReport.warnings` was referenced but not declared; the Files entry said "reports a warning". | `OrphanReport.warnings: tuple[str, ...] = ()` is added to the Files Modify entry and Design 2. |
| S3 | Minor | `ExportArchive.entries=()` was cited as a dataclass default at `transfer.py:26-31`; it is a call-site argument at `:86`. | The Delete entry now cites the `entries=()` argument at `workspace/transfer.py:86`. |
| S4 | Minor | The quoted target write did not match the code (`*rel.split("/")`). | The Evidence and Delete entries now describe the path-based target join without quoting the wrong expression. |
| S5 | Minor | The `size_bytes == 0` sibling at `cli.py:229` was not enumerated. | Added to the Delete list alongside `session.py:416-420`. |

### Round 1 assumptions review

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| A1 | Important | `LedgerEntry.adopted` was read but no code path set it `True`, so the adopted no-baseline promise was unreachable. | Design 8 now states `_adopt_prior` sets `_adopted=True` and `_persist_ledger` writes `entry.adopted` and `entry.pvc_uid`. Decision 23 and the adoption tests record it. |
| A2 | Important | The 098 dependency did not pin nested `.git` exclusion in the seed and export tar, so the deletion nested-`.git` test depended on an unresolved 098 behavior. | The Unverified assumption now pins `.git` exclusion at any depth in both the seed archive and the export tar. The deletion test uses a synthetic baseline containing `.git` paths, so it does not depend on 098's seed filter; the write-side `.git` guard remains 098's test. |
| A3 | Minor | The Review findings header claimed Round 1 and Round 2 were recorded while both subsections were placeholders. | The placeholders are replaced by these tables; the Round 2 tables follow. |
| A4 | Minor | "A Linux GNU tar emits `./`" was labelled Verified although the local probe used BSD tar. | Split: the command is Verified; the Linux GNU tar member shape and two zero blocks are Unverified and resolved by the kind probe. |
| A5 | Minor | Evidence line numbers are against pre-097 and pre-098 code. | Added a note that the citations are against `5baf5f4` and the dev agent must use the symbol-based sweep terms. |
| A6 | Minor | `OrphanReaper` took an "optional" baseline store; a missed construction site would silently leave the orphan baseline. | The store is now required. The production sites (`session.py:91`, `cli.py:237`, `cli.py:253`, `cli.py:297`) and test sites (`test_unit15_recovery_cleanup.py:119`, `:159`) are enumerated in Files and Tests. |
| A7 | Minor | The adopted-empty header's `archive_sha256` and `archive_size` were unspecified. | Design 1 now states they are empty and 0 for `origin=adopted`, and `load` accepts those values for that origin. |

### Round 2 structure review

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| S2-1 / A2-5 | Important | The adopted flag fix requires a durable `LedgerEntry.adopted`, but the recovery.py Files entry listed only `pvc_uid`; `adopted` was delegated to 098 without a declared home. | The recovery.py Files entry now declares `LedgerEntry.adopted: bool = False` alongside `pvc_uid`. 098 adds the field; 100 declares it if 098's revision drops it, and 100 owns the assignment. The Assumptions section keeps the fallback in one place. |
| S2-2 | Minor | The dead-code sweep still cited `transfer.py:26-31` for `ExportArchive.entries=()`. | Changed to the `workspace/transfer.py:86` call-site argument. |
| S2-3 | Minor | `PathNote` was listed in `deletion.py` but Design 7 said `export.py` defines the report. | `PathNote` and `MirrorReport` are defined in `workspace/deletion.py`; `export.py` imports and returns them. Files and Design 7 now agree. |
| S2-4 | Minor | `BaselineClaim.pvc_uid` and the separate `live_pvc_uid` parameter left the comparison target ambiguous. | `load(run, session, claim)` now uses `claim.pvc_uid` as the live UID; the signature and step 3 agree. |
| S2-5 | Minor | `ExportArchive.size_bytes` was retained but never read after the `size_bytes == 0` branch was deleted. | Design 3 states it remains `len(data)` for the transfer log and CLI report; validity uses the structural byte check. |
| S2-6 | Minor | The `load` steps did not enforce the `origin` and digest/size invariants. | `load` step 4 enforces `seed` non-empty digest and positive size, and `adopted` empty digest and zero size with zero entries. |
| S2-7 | Minor | 098's committed text still lists `baseline.py` and deletion. | 098's simplified revision is APPROVED, removes both, and owns `SeedArchive`/`SeedEntry`/`ExportArchive`/`ExportApplyReport`; 100 consumes it. Sequencing item 3 records the dependency as settled. |

### Round 2 assumptions review

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| A2-1 | Important | The TLC PASS was asserted for `tests/tla/LocalDeletion.tla`, which does not exist in the repo yet, so the result looked unreproducible. | The Concurrency model now says the verdict is for the gate module run in a scratch directory and the committed model is a Create deliverable. Verification item 3 says to reproduce the counts from the module described in the plan; if the committed content differs, its counts replace the gate counts. |
| A2-2 | Important | Design 4 deletes an unchanged seeded symlink by target string, while Design 5 said a leaf symlink pointing outside the workspace is rejected. | Design 5 now scopes the reject to the write path and states that deletion reads the link and unlinks the name without resolving the target, so an out-of-workspace target is safe. The deletion test adds an unchanged absolute-target symlink and asserts the target is untouched. |
| A2-3 | Important | `LeaseLostError.partial` had no anchored definition because 097's Files entry names only `ReferenceConflictError`. | Files errors.py now requires 097 to add `LeaseLostError` and `LeaseConflictError` to `errors.py` and to 097's own Files entry, and 100 adds only `partial`. The Assumptions section records the fallback location if 097 moves the class. |
| A2-4 | Minor | The adopted-empty writer had no method name. | Added `adopt_empty(claim)` to Design 1 and described its empty digest, zero size, and zero entries. |
| A2-6 | Minor | `_adopt_prior` was said to call `_persist_ledger`; it does not, the caller does. | Design 8 now says `_adopt_prior` sets `_adopted=True` and the subsequent `_persist_ledger` in `_do_prepare` writes it; the session.py Files entry names `self._adopted = False` initialization. |

### Round 3 (final) review

Round 3 was the third plan-skill round. Both reviewers found no Critical findings. The Important items below were fixed after the round closed, so those specific edits were not re-reviewed; the rest of the plan passed Round 3 unchanged. A later independent post-handover review found two Critical, five Important, and twelve Minor issues; those are recorded in `### Post-handover review` and are not a fourth round.

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| S3-1 | Important | `MirrorReport` had no field carrying the per-path `PathNote` values, so the CLI's per-path reason lines were unimplementable. | The report type now declares `preserved: tuple[PathNote, ...]` and `skipped: tuple[PathNote, ...]`, with `wrote` and `deleted` as counts. Design 7 and the CLI tests match. |
| S3-2 | Minor | Design 1 said "`started`, `complete`, and `fail`" but the method is `begin`. | Changed to `begin`. |
| S3-3 | Minor | Decision 15 omitted `exported` from the report field list. | Added `exported`. |
| S3-4 | Minor | The UID source was `self._volume.state.uid`, but 097 may replace `RunVolume.state` with a `VolumeState` return. | Design 1 and the Assumptions section now require `RunVolume.state` to remain the `PvcState | None` last observed, with a `get_pvc` fallback if 097 removes it. The workspace test asserts `RunVolume.state`. |
| A3-1 | Important | Files said 097 defines `LeaseLostError` in `errors.py` as fact, while Assumptions called the location Unverified and 097's own Files lists only `ReferenceConflictError`. | Files now states 097 must add `LeaseLostError` and `LeaseConflictError` to `errors.py` and to its own Files entry, with `concurrency/lease.py` as the recorded fallback. |
| A3-2 | Important | The 64-path chunk bound had no test that the fence runs per chunk rather than once for the whole pass. | Added a 10-candidate fence-count test (two calls) and a 130-candidate test (four calls: three chunk checks plus the final check). |
| A3-3 | Minor | `MirrorReport` field types were ambiguous between counts and collections. | Fixed with the typed declaration in S3-1. |
| A3-4 | Minor | Duplicate "started" wording finding. | Fixed with S3-2. |
| A3-5 | Minor | "Copies the module" overstated reproducibility because the section is prose, not TLA+ source. | Changed to "authors the module from this section's variable, action, and invariant list". |

The plan-skill loop is closed. Remaining risk: the Round 3 fixes and the post-handover fixes were not reviewed by a fourth round. Plan 098's simplified revision is APPROVED; this plan is ready to land after 097 and 098. A later editor should re-read the report type, the live-PVC UID rule, the `LeaseLostError` ownership sentence, the staging filesystem rule, and the fence-count tests together before implementation.

### Post-handover review

This independent review was run after the plan-skill loop. It is not a fourth round.

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| P1 | Critical | 098 is still BLOCKED and its current text creates `baseline.py`, local deletion, and an expanded `ExportReport`; 100 assumed the simplification was settled. | 098 is now APPROVED with the simplification and removes `baseline.py`, local deletion, and the public report growth. 100 is unblocked and consumes 098's `SeedArchive`/`SeedEntry`/`ExportArchive`. |
| P2 | Critical | The PVC UID source was contradictory: `RunVolume.state.uid` versus a live `get_pvc`. The stale source defeats the recreated-PVC check. | The live `get_pvc` UID under the Lease is the only authority. `_persist_ledger` preserves a non-empty ledger UID and never overwrites it with `RunVolume.state.uid`; a same-name recreated PVC with a new UID refuses export. Tests cover the stale-state case. |
| P3 | Important | `LeaseLostError`/`LeaseConflictError` were not anchored in 097's Files. | 100 requires 097 to land both and list them; if 097 lands without them, 100 adds both to `errors.py` first. `partial` remains 100's only addition. |
| P4 | Important | A lost-Lease reacquire clears `_adopted`, and the next `_persist_ledger` writes `adopted=False`. | `_persist_ledger` writes `entry.adopted = entry.adopted or self._adopted` and preserves a non-empty `pvc_uid`, so a durable adoption survives a reacquire. Tests cover the reacquire. |
| P5 | Important | `_same` compared the staging mode (0600), so every 0644/0755 export rewrote. | `_same` compares the target's `stat_at` mode with the member's safe mode; it never reads the staging mode. The second-export no-op test covers 0644/0755. |
| P6 | Important | Staging in the system temp directory can fail `os.replace` with `EXDEV`. | Staging is created under the workspace root (`.fabriek-staging-<uuid>`, 0700), excluded from policy and export, and removed in `finally`; a caller-provided staging dir must be on the same filesystem. `EXDEV` is a hard error. |
| P7 | Important | The write path had no target-side directory creation for a new nested file. | The write path creates missing target directories with `mkdir_at` under `open_dir_at`, no-follow, before `create_file_at`/`replace_at`; `os.makedirs` is not used. Tests cover a new `src/app.py` target. |
| P8 | Minor | `ExportArchive` field ownership was not pinned. | `ExportArchive(stream, members, valid, size_bytes)` is pinned; 098 removes `entries`; 100 does not redefine the type. |
| P9 | Minor | Removing the `_extract` non-file skip would try to write directories/symlinks as files. | The dead-code entry now removes only the `present` derivation; the regular-file write guard stays. |
| P10 | Minor | `ExportMirror.plan`'s `state_dir` keyword and `ExportPlan.state_dir` were not listed. | `plan(workspace, policy, state_dir=...)` and `ExportPlan.state_dir` are in Files and Design 5. |
| P11 | Minor | `prune_orphans` had no owner; `DeletionCandidate` was unused. | `SeedBaselineStore.prune_orphans(ledger_dir)` is defined; `DeletionCandidate` is removed. |
| P12 | Minor | Tests omitted the modified export files, the reset-with-no-ledger path, and the symlinked baseline file. | The test bullets now cover `test_unit15_export.py`, `test_unit15_export_safety.py`, reset with a baseline and no ledger, and a symlinked session file. |
| P13 | Minor | A symlinked session baseline file could be followed. | `load` opens with `O_NOFOLLOW` and requires a regular file; a symlink is corrupt. |
| P14 | Minor | `reset --run` opened the cluster before the no-ledger baseline check. | The no-ledger baseline path clears offline and returns before any cluster open; the test asserts no cluster call. |
| P15 | Minor | The TLA prose had no variable list and used a global existential for a per-actor property. | The model section now lists variables and actions; the invariants are per-actor (`deletedBy`), and the action guards carry the fence and seeded observation. |
| P16 | Minor | The reaper warning was said to go on a session log it does not have. | The warning goes in `OrphanReport.warnings`; the caller prints or logs it. The CLI test asserts the warning. |
| P17 | Minor | The plan had no status header, and "the loop is closed" overstated readiness. | Added `Status: APPROVED (apply after 097 and 098; assumptions review fixes applied)` and reworded the close note to say the post-handover fixes were not fourth-round reviewed. |
| P18 | Minor | `test_unit15_transfer.py` still calls `open_seed_stream` if it is removed. | The test scope says to switch callers to `build_seed` or keep the delegate. |
| P19 | Minor | The focused verification omitted `test_unit15_docs.py`, and the docs test was thinner than Files. | Added the docs test to the focused command and asserted baseline location and deletion rules. |

### Post-handover assumptions review (2026-12-10)

This independent review was run after the post-handover structure review. It is not a fourth plan-skill round.

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| R1 | Critical | Baseline entry paths were never validated, so a corrupt or edited baseline could delete outside the workspace through `..` or an absolute path. | Design 1 step 4 validates every `BaselineEntry.path` with 098's canonicalizer, rejects absolute, drive, NUL, `..`, interior `.`, and duplicate paths, and Design 4 condition 4 re-checks containment immediately before `unlink_at`. Tests cover `../x`, `src/../../x`, absolute, NUL, `src/./app.py`, and duplicates. |
| R2 | Critical | `archive.valid` was not a deletion precondition, so a constructed invalid archive's empty member list could delete every seeded file. | Design 3 and Design 4 condition 0 require `archive.valid is True`; `ExportMirror.apply` refuses an invalid archive before any write or delete; a constructed `valid=False` test is added. |
| R3 | Important | `_same` compared the staging digest with the remote digest (tautological) and never read the target, so remote updates and local edits were mishandled; the 0000/0111 idempotence claim contradicted 098. | Design 6 now uses 098's exact target `lstat`, mode, size, and `O_NOFOLLOW` digest comparison against the staged sha256; Decision 14 and the tests record the 0000/0111 second-export exception. |
| R4 | Important | The 097/098/100 chain was circular, and 098's `ExportApplyReport`/`apply(seed=...)` and `gone.txt` test were not explicitly reversed. | Sequencing item 4 assigns 097's promotion test a fake baseline lookup, 100 replaces it with `SeedBaselineStore`, 100 replaces `ExportApplyReport`/`apply(seed=...)` with `MirrorReport`/`apply(baseline)`, and the `gone.txt` assertion is inverted in 100's Files and Dead code. |
| R5 | Important | The adopted flag could be lost between `_adopt_prior` and the final `_do_prepare` persist. | Design 8 and Decision 23 require `_adopt_prior` to persist `adopted=True` and the live `pvc_uid` immediately before any risky prepare step; adoption tests cover a failure before the final persist. |
| R6 | Important | CLI export deleted local files without the same-machine workspace guard. | Design 8 and Decision 27 take `LocalWorkspaceGuard` around CLI apply/delete; the CLI test covers two runs sharing one workspace. |
| R7 | Important | The PVC UID check protected export only; reap, cleanup, and reset deleted a recreated same-name PVC by name. | Design 2, Files, Decisions 17/19/26, and tests require a live UID comparison before every PVC delete in reaper, cleanup, reset, abandon, and close. |
| R8 | Important | The TLA invariants were global existentials, not per-actor, so A could delete after B's fence or observation. | The model now uses `fenced[c]`, `observed[c]`, and `deletedBy[c]`; the per-actor model was rerun and passes at 13,695 generated, 4,338 distinct, depth 16. Decisions 28 records it. |
| R9 | Important | Interior `.` segments turned a present remote file into a deletion candidate. | 098's canonicalizer now drops interior `.`; Design 3/4 and the tests add `src/./app.py` as present and never deletable. |
| R10 | Important | The check-to-unlink placement was accepted but untested; a two-loop implementation would pass. | Design 5 and Decision 12 require the final `stat_at`/`readlink_at` immediately before `unlink_at`; the deletion test instruments `safefs` and asserts the call order. |
| R11 | Important | `_do_export` step 1 called the removed `_check_lease()` instead of 097's live fence. | Design 8 step 1 now calls `fence()`; the session wiring test asserts the fence path. |
| R12 | Minor | Status said APPROVED while P1/P17/S2-7 said BLOCKED; Assumptions called 097/098 Unverified; Files told 100 to add already-owned types. | Status is `APPROVED (apply after 097 and 098; assumptions review fixes applied)`; P1/P17/S2-7 now record 098 as APPROVED and the ownership is 097/098-owned, 100-consumed. |
| R13 | Minor | `begin`/`fail` could downgrade a complete baseline. | Design 1 refuses to replace `complete` with `pending` or `failed`; the baseline tests cover both. |
| R14 | Minor | `_do_export` had no missing-ledger branch and would dereference `entry`. | Design 8 step 2 raises the explicit no-ledger refusal before dereferencing; the session test covers it. |
| R15 | Minor | Full `reset` opened the cluster before pruning an orphan baseline. | Design 2 and the CLI test prune orphan baselines before any cluster open for both `reset` and `reset --run`. |
| R16 | Minor | The source scan did not ban path-based `os.makedirs`, `open`, `os.replace`, or `os.unlink` in `export.py`/`deletion.py`. | Verification item 5 bans those calls outside `safefs.py`. |
| R17 | Minor | `safefs.py` ownership was ambiguous between 098 and 100. | 098 creates `safefs.py` with the write primitives; 100 modifies it and adds `readlink_at`/`unlink_at`; 100's Files records the fallback if 098 inlines them. |
| R18 | Minor | The session logged counts only, not the per-path notes. | Design 7 and the session test emit one `export_note` per `PathNote`. |
| R19 | Minor | The conformance export check was false-green for the public type. | The test asserts `type(report) is ExportReport` and exactly `exported`/`detail`. |
| R20 | Minor | The fake gateway's default export archive was empty and invalid. | The fake default is a valid empty tar; a separate zero-byte case still raises. |
| R21 | Minor | The pre-100 refusal's `--config /path/to/config.json` could not be rendered by the session. | Design 9 uses `--state-dir` and a generic CLI in the session message; the CLI adds `--config` only when supplied. |
| R22 | Minor | `DeletionPass` had no constructor or method contract. | The type is removed; `delete_absent(...) -> int` is pinned in Design 7. |
| R23 | Minor | A final-fence failure after a complete pass dropped the report. | Design 7 and the concurrency-faults test emit `export_partial` with the complete report before re-raising. |
| R24 | Minor | The GNU tar premise was unverified for the operator-supplied transfer image. | The README requires GNU tar for `transfer_image`; the kind probe runs the configured image. |
| R25 | Minor | `test_unit15_session_wiring.py` was not in Files. | Added to Files and Tests. |
| R26 | Minor | BR-WS-19 was named but not defined. | The business-rules Files entry now defines BR-WS-19. |
| R27 | Minor | The POSIX note claimed the plugin README documents WSL2. | The plugin README states POSIX-only and points to WSL2; Verification item 7 matches. |
| R28 | Minor | `ExportArchive.stream` position after the parse was not pinned. | 098 returns a fresh offset-0 stream; 100 seeks to 0 before extraction and tests a changed remote file writes after the parse. |
| R29 | Minor | `test_unit15_workspace.py` Files wording implied `RunVolume.state` was the UID authority. | Files now says `RunVolume.state` is display-only and `get_pvc` is the authority. |

All R1-R29 fixes are applied. The plan-skill loop remains closed; this independent review was not fourth-round reviewed.
