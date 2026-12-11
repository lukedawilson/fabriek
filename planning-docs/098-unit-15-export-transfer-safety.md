# Unit 15 export and transfer safety - Plan

> **Status: COMPLETED**
>
> This revision applies the approved Round 3 simplification: local deletion
> reconciliation moved to plan 100. This plan has no baseline store and no
> local delete path.

**Goal:** Make export and transfer safe without local deletion reconciliation: capture the exact seeded bytes before transfer, validate one typed remote inventory, apply remote files through a no-follow directory-fd write path with staging validation and mode preservation, wait for transfer containers, propagate the remote exit status, reject empty or corrupt archives, exclude `.git` at any depth and the state directory, and report seeded paths that the validated remote inventory no longer contains. Local deletion is plan 100.

**Size:** Large. Archive snapshot and seed-entry model, transfer and gateway protocol changes, a rewritten export apply path, session and CLI wiring, a plugin-local report, and their tests. One durable ledger field (`adopted`), no baseline store, and no new module.

**Tech stack:** Python 3.12, `kubernetes` 36.0.3, POSIX file descriptors (`O_NOFOLLOW`, `O_DIRECTORY`, `dir_fd`), `tarfile`, `hashlib`, pytest, Hypothesis.

## Evidence

- `WorkspaceTransfer.seed` creates the transfer pod and immediately calls `exec_stream` with the seed stream. It does not wait for the container, ignores the return code, and deletes the pod in `finally` (`workspace/transfer.py:43-62`). `export` does the same (`:64-87`).
- `WorkspaceTransfer.export` returns `ExportArchive(stream=BytesIO(data), entries=(), size_bytes=len(data))` even when the remote `tar` failed, as long as `exec_stream` returned (`workspace/transfer.py:85-87`). `session._do_export` treats `size_bytes == 0` as success and records `export_completed` (`session.py:416-420`). `cli.export_workspace` has the same zero-size branch (`cli.py:229-230`).
- `ClusterGateway.exec_stream` calls `kubernetes.stream.stream` without `binary=True` (`cluster/gateway.py:460-469`). In the pinned client, the default `binary=False` decodes every payload as UTF-8 and replaces invalid bytes (`kubernetes/stream/ws_client.py:240-258`). Binary exports are corrupted before they reach `ExportMirror`.
- `ClusterGateway.exec_stream` never calls `close_channel(0)`, so a v5 stdin stream has no EOF signal. It returns `0` unconditionally and discards stderr (`cluster/gateway.py:460-505`). The pinned `WSClient` exposes `subprotocol`, `close_channel(channel)`, and a `returncode` property that can raise while reading the error channel (`ws_client.py:63-80`, `:146-152`, `:283-305`).
- `ContainerStatus` has no `running` field and there is no readiness wait; `PodState.phase` is the only state (`cluster/gateway.py:34-58`).
- `WorkspaceExport.apply` walks only staged files (`workspace/export.py:50-70`). It writes `target = os.path.join(plan.workspace, rel)` without checking symlinked ancestors, uses `mkstemp` (0600) and `os.replace`, and compares only bytes in `_same` (`:98-127`). It has no deletion path.
- `WorkspaceArchive.validate_member` only replaces backslashes and returns the member name (`workspace/archive.py:40-55`). Real `tar -c -C <dir> .` emits `./`-prefixed names, and GNU tar emits directory members with a trailing slash. A naive `present` set therefore misses every remote file.
- `WorkspaceArchive.plan_local` uses `os.path.isfile`, which follows symlinks, and includes a nested `.git` file (worktree/submodule gitlink) (`archive.py:65-84`). `open_seed_stream` adds each file by path, so the bytes streamed are read after planning and can differ from the bytes the plan described (`archive.py:116-125`).
- `WorkspaceTransfer.export` runs `tar -c -C <mount> .` (`workspace/transfer.py:74-75`). The target transfer image is Linux GNU tar; the expected shape is a `./` root member, `./`-prefixed names, and two zero end-of-archive blocks.
- `RecoveryLedger.LedgerEntry` has no `adopted` field (`recovery.py:39-65`). Plan 100 requires a durable `adopted` flag to distinguish an adopted run from a genuinely missing baseline.
- `src/fabriek/plugin/contract.py:227-231` `ExportReport` has exactly `exported` and `detail`. The public contract must not grow deletion or audit fields.
- Existing tests build `ExportArchive(entries=(), size_bytes=0)` and assert the zero-size success path (`tests/test_unit15_export.py:38-56`, `tests/test_unit15_transfer.py`, `tests/test_unit15_cli.py`).

## Files

**Create:**
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/safefs.py` (`open_root`, `open_dir_at`, `stat_at`, `open_file_at`, `create_file_at`, `mkdir_at`, `replace_at`; the only path used by the no-follow write path; plan 100 adds `readlink_at` and `unlink_at`).
- `tests/test_unit15_export_safety.py`.

**Modify:**
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/archive.py` (`SeedArchive`, `SeedEntry`, `build_seed`; one canonicalizer used by `validate_member`; `plan_local` includes regular files and symlinks with `lstat`, excludes a `.git` component at any depth and the `.fabriek-staging-*` prefix at the workspace root, and counts symlinks as zero bytes; `estimate_bytes` uses the same rule).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/transfer.py` (`ArchiveMember`, `ExportArchive(stream, members, valid, size_bytes)`, `export(workspace, policy)`, one validated parse, GNU root and trailing-slash normalization, typed members, structural end-of-archive check, readiness wait, binary stream, stdin EOF, return code and stderr, `.git`, staging-prefix, and state-directory tar excludes).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/export.py` (`ExportApplyReport`, `plan` creates the staging directory under the workspace root, `apply(archive, plan, policy, seed=None, fence=None)`, staging validation, no-follow dir-fd writes, preflight, mode preservation, `_same` digest plus mode, cleanup in `finally`, remote-deletion audit).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cluster/gateway.py` (`ContainerStatus.running`, `wait_for_container_started`, `exec_stream(binary=True)`, v5 subprotocol check, `close_channel(0)`, safe return code and stderr).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/session.py` (`self._seed`; `build_seed` before `transfer.seed`; 097 fences around transfer, apply, and the final `export_completed`; apply with the seed and fence; remove the zero-size branch; public `ExportReport` from the local report).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cli.py` (export without a seed, 097 lease and final fence, local report printing, no zero-size branch; no baseline load).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/recovery.py` (`LedgerEntry.adopted: bool = False`; plan 100 owns the durable never-clear rule).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/settings.py` (`Timeouts.transfer_ready_seconds`, config key `transfer_ready_timeout_seconds`, default 120).
- `tests/support/unit15_fake_gateway.py` (Pending then Running transfer pod, `ContainerStatus.running`, binary stdin capture, stdin EOF record, configurable return code, GNU-shaped export tar helper).
- `tests/test_unit15_export.py` (new `ExportArchive` shape and `apply` signature; caller-supplied staging fixtures move under the workspace root; no zero-size success test).
- `tests/test_unit15_transfer.py` (readiness, binary fidelity, stdin EOF, return code, typed members, root and trailing slash, empty tar, truncation).
- `tests/test_unit15_gateway.py` (098 adds readiness, binary, v5, `close_channel(0)`, return-code and stderr tests to the base file owned by 097).
- `tests/test_unit15_session.py` (seed snapshot before transfer, apply with seed and fence, final fence, no zero-size branch, no deletion).
- `tests/test_unit15_cli.py` (export without a seed, final fence, report lines, clean `LeaseLostError`, no zero-size branch, local-only file preserved).
- `tests/test_unit15_adoption.py` (adopted session has no in-memory seed; export writes and removes no local-only path).
- `tests/test_unit15_recovery_cleanup.py` (`LedgerEntry.adopted` default, old JSON without the key, round-trip; no writer in 098).
- `tests/test_unit15_workspace.py` (`plan_local` symlinks, nested `.git` file, state directory, `estimate_bytes`).
- `tests/test_unit15_settings.py` (`transfer_ready_timeout_seconds` default and override).
- `tests/test_unit15_conformance.py` (public `ExportReport` still has exactly `exported` and `detail`; the local report is not public).
- `tests/test_unit15_concurrency_faults.py` (fence loss before transfer, before apply, after apply; no `export_completed`).
- `tests/test_unit15_docs.py` (README and CONCURRENCY wording).
- `plugins/fabriek-kubernetes/README.md` (no local deletion in this version, `.git` and state-directory exclusion, no-follow apply, readiness, v5).
- `plugins/fabriek-kubernetes/CONCURRENCY.md` (097 fence use, no new lock, write residual).
- `aidlc-docs/construction/unit-15/functional-design/business-rules.md` (BR-WS-07, BR-WS-11, BR-WS-12, BR-WS-18; plan 100 adds BR-WS-19).

**Delete:**
- The `ExportArchive.entries` field and every `entries=()` argument.
- The `size_bytes == 0` success branches at `session.py:416-420` and `cli.py:229-230`.
- The `workspace.endswith(normalized)` suffix filter at `workspace/export.py:90`.
- The path-based `target = os.path.join(plan.workspace, rel)` write and the `tempfile.mkstemp` replacement at `workspace/export.py:62-65` and `:112-127`.
- The silent `if not data: return` empty-archive path in `_extract`.
- `WorkspaceArchive.open_seed_stream`, `WorkspaceArchive.build_tar`, and `ArchiveStream` if no caller remains.
- The `os.path.isfile` file test in `plan_local` (replaced by `lstat`).

**Read (context only):**
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/policy.py` (`is_export_path`, `is_excluded`, `state_dir`).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/volume.py` (`RunVolume.state`; plan 100 uses the PVC UID).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/lease.py` and `maintenance.py` (097's `Fence` and `LeaseLostError`).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/identity.py`.
- `src/fabriek/plugin/contract.py:220-231` (`ExportRequest`, `ExportReport`).
- `planning-docs/100-unit-15-local-deletion.md` (the downstream owner of the seed types, the baseline, and deletion).

## Design

### 1. Scope and ownership

Plan 098 ships safe transfer and safe apply only. It never deletes a local-only path and never creates a durable baseline. Plan 097 owns the run Lease, the live fence, prepare/quarantine, and the gateway factory. Plan 099 owns egress proxy wiring and prune. Plan 100 owns the persistent seed baseline, the local deletion pass, the adopted no-baseline path, `PvcState.uid`, `LedgerEntry.pvc_uid`, baseline cleanup, and the deletion concurrency model.

098 keeps the exact seed capture in memory and returns typed seed entries so plan 100 can write its baseline from the same source. 098's export reports which seeded paths the validated remote inventory no longer contains; it does not act on that report.

### 2. Exact seed capture

`WorkspaceArchive.build_seed(plan) -> SeedArchive` builds one in-memory tar snapshot before the transfer starts. Each `SeedEntry` has exactly the fields plan 100 consumes:

```text
SeedEntry(path: str, kind: str, mode: int, size: int,
          sha256: str, link_target: str)
SeedArchive(stream: io.BytesIO, entries: tuple[SeedEntry, ...],
            sha256: str, size_bytes: int)
```

`kind` is `file` or `symlink`. For a regular file, `mode` is `stat.S_IMODE(lstat.st_mode)`, `size` is the byte length, `sha256` is the digest of the exact bytes placed in the tar, and `link_target` is empty. For a symlink, `mode` is the link's `S_IMODE`, `size` is 0, `sha256` is empty, and `link_target` is the exact `os.readlink` string. `SeedArchive.sha256` is the digest of the complete tar stream and `size_bytes` is its length.

`build_seed` reads each regular file exactly once with `O_RDONLY | O_NOFOLLOW` into the buffer it hashes and adds. A file that changed type or vanished after `plan_local` raises `BackendConfigurationError`; the seed never silently omits an entry. Symlinks are archived with `tarfile.SYMTYPE` and the captured target, never followed. The tar is written with deterministic member order (the sorted plan entries) and copies mode, mtime, uid, and gid from `lstat`. Memory use is O(seed size), the same as the current buffered stream.

`plan_local` changes from `os.path.isfile` to `lstat` and includes both regular files and symlinks. A symlinked directory found in `dirnames` is added to the entries as a symlink and removed from the walk so it is not followed. A broken symlink in `filenames` is included. `.git` is excluded at any depth for both directories and files. The state directory is excluded by realpath. `estimate_bytes` counts regular files and zero for symlinks. The seed tar has no `./` root member; the export side handles that shape separately.

A test builds a seed, edits a file, then calls `transfer.seed` and asserts the gateway received the pre-edit bytes and the pre-edit digest. This is the exact-capture guarantee plan 100 relies on.

### 3. Seed transfer

`WorkspaceTransfer.seed(plan, seed: SeedArchive) -> TransferReport` creates the pod, calls `wait_for_container_started`, then calls `exec_stream` with `seed.stream`, `binary=True`, and the transfer deadline. It returns `TransferReport(entries=len(seed.entries), bytes=seed.size_bytes)` only after stdin EOF and a zero remote exit. A readiness timeout, a non-zero exit, a missing return code, or a read failure raises. The pod is deleted in `finally`.

No baseline is written. The seed snapshot lives on the session instance as `self._seed`; a new session or the CLI has no seed, which only means the remote-deletion audit is unavailable. It never weakens the write path and it never authorizes deletion.

### 4. One validated remote inventory

`WorkspaceTransfer.export(workspace, policy) -> ExportArchive(stream, members, valid, size_bytes)`. The returned `stream` is a fresh `BytesIO` positioned at offset 0, independent of the parse cursor; `ExportMirror.apply` seeks it to 0 before extraction. The local workspace path is needed to compute the state-directory path relative to the mount when the state directory sits inside the workspace. The single parse produces typed members:

```text
ArchiveMember(path: str, kind: str, mode: int, size: int,
              link_target: str)
```

`kind` is `file`, `dir`, `symlink`, `fifo`, `device`, or `other`. `mode` is `member.mode & 0o7777`, `size` is the file size for a regular file and 0 otherwise, and `link_target` is the member linkname for a symlink and empty otherwise. `path` is canonical: backslashes replaced, repeated leading `./` removed, empty and interior `.` segments dropped, repeated slashes collapsed, trailing `/` removed. The raw root member (`""`, `"."`, `"./"`, or repeated `./`) is skipped and is never treated as an empty archive. Absolute paths, drive prefixes, `..` segments, NUL bytes, duplicate canonical paths, and any path under the plugin staging prefix are rejected or skipped. A tar whose only member is the root is a valid empty inventory, not an empty archive.

A zero-byte stream raises `BackendExecutionError`. A stream that `tarfile` cannot parse, or that fails the structural check below, raises. `valid` is `True` on every returned archive; `ExportMirror.apply` refuses `valid=False`, so a constructed archive that bypassed `export` cannot reach the workspace. `size_bytes` remains `len(data)` for the transfer log and is never a success test.

The structural check rejects truncation and trailing garbage: compute `end = max(member.offset_data + member.size for all tar members, default=0)`, `marker_start = ceil(end / 512) * 512`, require `len(data) >= marker_start + 1024`, and require every byte from `marker_start` to the end to be zero. This rejects a tar cut at a member boundary, a member whose declared data overlaps the zero blocks, trailing bytes after the end marker, and a stream with no end-of-archive marker. A valid empty tar (1024 zero bytes) has `end=0`, `marker_start=0`, and passes. The transfer pod runs GNU tar, which always writes the two zero blocks.

A valid tar with zero non-root members is allowed. All seeded paths are then absent from the remote inventory, which is the correct mirror of an empty remote workspace.

### 5. No-follow apply

`ExportMirror.apply(archive, plan, policy, seed=None, fence=None) -> ExportApplyReport`:

1. Refuse `archive.valid is not True`.
2. Resolve `root = os.path.realpath(plan.workspace)` and open it with `O_RDONLY | O_DIRECTORY | O_NOFOLLOW`. `plan()` creates the staging directory under the resolved workspace root as `.fabriek-staging-<uuid>` with mode 0700, so the final rename never crosses filesystems. The staging prefix is excluded from `plan_local`, the seed archive, the export tar, the inventory, and the write filter, and the directory is removed in `finally`. A caller-provided staging path must be under the workspace root, is created 0700 when absent, and must otherwise be an empty real directory; a symlink, a non-empty directory, or a path outside the workspace is rejected. `apply` opens it with the same flags and requires `os.stat(staging).st_dev == os.stat(root).st_dev`; a different device is a hard `BackendConfigurationError` and is never replaced by a cross-device copy.
3. Validation phase, before any workspace write. For every member:
   - Skip `.git` components, state-directory paths, paths outside `policy.is_export_path`, and paths `policy.is_excluded`.
   - Canonicalize with the same normalizer as the transfer parse and run the containment check against both staging and workspace roots.
   - Only regular files are materialized. A directory member is recorded as present but creates nothing. A symlink, FIFO, device, or other member is recorded as present but is never written.
   - Create parent directories in staging with `mkdir_at` (0755) and files with `O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW` (0600), write the bytes, hash them, and `fchmod` to the safe mode. A parent that is already a non-directory, a duplicate path, or a staging containment failure aborts the whole export with no workspace write.
4. Preflight every target through directory fds. Missing parent directories are allowed and will be created in the write phase. A present parent that is not a real directory, or a leaf that is a directory, FIFO, socket, or device, aborts the whole export with `BackendExecutionError` and leaves the target untouched. A leaf regular file or symlink is allowed.
5. Call `fence` once after preflight and before the first write when a fence is supplied. A fence failure cleans staging and writes nothing.
6. Write phase. For each staged file in sorted path order, open the target parent chain with `open_dir_at` (`O_NOFOLLOW | O_DIRECTORY`), create missing directories with `mkdir_at`, and compare with `_same`. If different, re-check the leaf with `lstat`: a regular file or symlink is replaced, and a directory, FIFO, socket, or device raises `BackendExecutionError` before the rename. Open the staged file's parent directory with `open_dir_at` from the staging root; use that parent fd as `src_dir_fd` and the target parent fd as `dst_dir_fd` in `os.replace(staged_name, target_name, ...)`. The staging file already carries the safe mode. `os.replace` replaces the target name itself, so a leaf symlink is replaced and its target is never followed or modified. An ancestor symlink fails the `open_dir_at` check and preserves the whole export. A `replace` failure is `BackendExecutionError`; the target is unchanged because the rename is atomic. A concurrent leaf swap between the re-check and the rename is the same local-editor race as the mode check and is accepted; the rename itself never follows the object.
7. `finally`: close every directory fd opened by this call, then remove the staging directory. A cleanup failure is logged and does not mask the primary error. A process crash can leave an inert staging directory under the workspace root; it is excluded from every seed, export, and write, and is never read by a later export.

Validation and preflight are all-or-nothing across the archive. A write-phase I/O failure can leave earlier files replaced; the export raises, `export_completed` is not recorded, and a later export repairs the rest. The plan does not claim multi-file atomicity.

### 6. Modes and `_same`

The safe mode is `member.mode & 0o777`: setuid, setgid, and sticky are stripped; read-only, executable, and group and other bits are preserved. Staging files are created 0600 and written before `fchmod(safe_mode)`, so a `0000` or `0111` member is writable while it is being staged and is correct after replacement.

`_same(staging, target, safe_mode, size, staged_sha256)` is true only when all of these hold: the target is a regular file by `lstat`, `stat.S_IMODE(target.st_mode)` equals `safe_mode` (a special-bit-only difference is a write, which strips the bit), `target.st_size` equals `size`, and the target digest read with `O_NOFOLLOW` equals `staged_sha256`. A target symlink, directory, FIFO, or device is not the same. A target whose open raises `EACCES` or `EPERM` (0000 or 0111) is not the same and is replaced; a `0000` or `0111` target is therefore rewritten on every export, and a test records that deliberate exception to idempotence. A target that vanished (`ENOENT`) or was swapped to a symlink (`ELOOP`) is not the same and is replaced by name.

The second export of a readable unchanged workspace returns `written=0` and `exported=False`. A mode-only change is a write. A `0444` member round-trips and remains readable; a `0000` or `0111` member round-trips with its unreadable mode.

### 7. `.git` and the state directory

`.git` is excluded at any depth from the seed walk, the remote export tar, the inventory, and the write path. A path with any component exactly `.git` is excluded; `.gitignore` is not. The export tar command adds `--exclude=.git`, `--exclude=*/.git`, `--exclude=./.git`, and `--exclude=./*/.git`; the parser and the write filter reject any `.git` component that survives, so the stream and the workspace are both protected even if a tar implementation ignores a pattern.

The plugin staging directory is excluded at the workspace root from `plan_local`, the seed archive, the export tar (`--exclude=./.fabriek-staging-*` and `--exclude=.fabriek-staging-*`), the inventory, and the write filter. It exists only during an export, is mode 0700, and is removed in `finally`.

The state directory is the core-supplied `policy.state_dir`. When its realpath is inside the resolved workspace, the export tar adds the equivalent `--exclude` patterns for its relative path and the parser and write filter skip the same prefix. When it is outside the workspace, no tar exclude is needed. The write path's no-follow ancestor checks prevent a symlink inside the workspace from redirecting a write into the state directory.

### 8. Remote-deletion audit, no deletion

`ExportApplyReport(exported, written, absent, absent_available, detail)` is plugin-local. `written` is the number of replaced files. `exported` is `written > 0`. When a `SeedArchive` is supplied, `absent` is the sorted tuple of seeded paths absent from `archive.members` and `absent_available` is true; when no seed is supplied, `absent` is empty and `absent_available` false. `present` includes every typed member, so a remote directory, symlink, FIFO, or device at a seeded path counts as present. `detail` is `wrote=N absent=N` or `wrote=N absent=unknown`.

`apply` never unlinks a path the remote inventory lacks, never recurses, and never removes a local-only path. A seeded path absent from the remote is reported only, and a local edit at that path is left untouched. A local file that is not in the seed and not provided by the remote is never read or touched. A directory, FIFO, socket, or device at a path the remote provides as a regular file fails preflight and the whole export; at any other path it is left untouched. Excluded paths, `.git` components, and state-directory paths are skipped. A writable path that the remote provides is replaced by the remote version, including a local edit at that path; that is the existing export semantic, not the deletion feature. The public `fabriek.plugin.ExportReport` is unchanged; the session returns `ExportReport(exported=report.exported, detail=report.detail)` and logs the local report. Plan 100 owns every action on `absent`.

### 9. Session, CLI, and fences

Session `_do_prepare` keeps `self._seed = None` at construction. After the 097 fence and before `transfer.seed`, it calls `build_seed(plan)`, assigns `self._seed`, and passes the same object to `transfer.seed`. On `_adopt_prior`, `self._seed` stays `None`; adoption does not invent a seed.

Session `_do_export`:

1. The 097 fence.
2. `transfer.export(self._workspace, self._policy)` (readiness, binary, exit status, one validated parse).
3. `mirror.plan(self._workspace, self._policy)`.
4. `mirror.apply(archive, plan, self._policy, seed=self._seed, fence=self._fence)`.
5. The 097 fence again.
6. `record_export_completed`, `_persist_ledger`, emit `export_complete` with `exported`, `written`, and `absent` counts; emit `export_absent` with the path list when available and non-empty.
7. Return the public `ExportReport`.

A fence failure before apply writes nothing. A fence failure before the write phase cleans staging and writes nothing. A fence failure after apply leaves the written files, does not record `export_completed`, and the next export re-applies. The zero-size branch is gone; a valid empty tar succeeds with `written=0`.

CLI `export_workspace` uses 097's ordering: acquire the run Lease and heartbeat, `load_verified`, assert `entry.run == args.run`, `transfer.export(entry.workspace, policy)`, plan, apply with `seed=None` and the 097 fence, call the 097 fence again, save `export_completed`, reap. It prints `exported run {run}: wrote=N absent=unknown` and notes that the CLI has no seed inventory and leaves local-only files unchanged. It never loads a baseline. A `LeaseLostError` prints `FAIL: {error}` and returns 1; no success line follows a `FAIL:` line. A zero-byte or invalid archive prints `FAIL:` and does not change the ledger.

`LedgerEntry.adopted` is added with default `False` so old ledger JSON without the key loads false. 098 never writes it. The durable rule belongs to plan 100: `_adopt_prior` sets an in-memory flag and `_persist_ledger` writes `entry.adopted = entry.adopted or self._adopted`, so an earlier true value written by 097's prepare code is never cleared. 098 has no adopted-specific export branch.

### 10. Readiness and exec protocol

`ClusterGateway.wait_for_container_started(pod, namespace, *, container, timeout) -> None` polls `get_pod` until a `ContainerStatus` for `container` has `running=True`. It returns immediately on Running, raises `BackendExecutionError` when the container is terminated or the pod is Failed or Succeeded before Running, and raises `BackendTimeoutError` when the bound expires. A pod that is not visible yet is retried until the bound. `ContainerStatus` gains `running: bool = False`; `_pod_state` sets it when `cs.state.running` is present. The bound is `Timeouts.transfer_ready_seconds`, config key `transfer_ready_timeout_seconds`, default 120; `Timeouts.transfer_seconds` remains the transfer deadline.

`exec_stream` gains `binary: bool = True`. The real gateway passes `binary=True` to `kubernetes.stream.stream`, checks `resp.subprotocol` immediately after the client is created, and raises `BackendCapabilityError` with the observed subprotocol when it is not `v5.channel.k8s.io` (v4 or None). This check happens before any stdin write, so a v4 server cannot cause a 30-minute hang. After stdin EOF it calls `resp.close_channel(0)`, then drains stdout and stderr on the existing deadline. Stdout bytes are written unchanged to a binary sink. Stderr is accumulated (bounded to 8192 bytes) and included in every failure message.

The return code is read through one safe helper: a missing attribute, a property exception, `None`, or a non-zero value raises `BackendExecutionError` with the stderr text; only `0` returns. This replaces the unconditional `return 0`. `WorkspaceTransfer.seed` and `export` call the readiness wait after `create_pod` and before `exec_stream`.

### 11. Compatibility and migration

This plan removes no local-only path, so a run created by any earlier plugin version exports safely: remote files are applied under the writable-path and `.git`/state-directory rules, and every local-only file or local edit that the remote no longer has is kept. No baseline, seed inventory, or migration step is required for a safe export. Pre-098 runs simply keep all local files.

098 persists no seed baseline. A run seeded by 098 and resumed after 098 has no in-memory seed, so its export writes remote files and reports the audit as unavailable; it still removes no local-only path. Plan 100 owns the durable baseline and the migration rule for runs that have none. Plan 100's baseline is built from the `SeedEntry` fields in this plan, and its prepare-promotion check for the crash after a complete seed and before `prepared=True` is supplied by plan 100, not by 098. Until plan 100 lands, 097's missing-baseline path quarantines such a PVC, which preserves it for reset and re-seeds nothing.

### 12. Rejected alternatives

- Local deletion reconciliation in 098 was rejected: it requires the durable baseline and the check-to-unlink analysis that plan 100 owns, and it drove most of the Round 3 blockers.
- Hashing the workspace after extraction was rejected: a concurrent edit changes what the baseline would claim was seeded.
- Trusting an empty member list as success was rejected: a zero-byte or truncated stream would make every seeded path look absent.
- Treating a valid empty tar as an error was rejected: an empty remote workspace is a real state.
- Keeping the `entries=()` tuple was rejected: it has no type or inventory and invites the zero-size success path.
- Following a leaf symlink for comparison or write was rejected: the link target can be outside the workspace. The link name is replaced atomically instead.
- Writing a temporary file in the target directory was rejected: the staging directory already holds the validated bytes, and a same-filesystem rename is atomic without leaving a second temp name in the target directory.
- Deleting directories recursively was rejected: export owns files, not directory trees.
- Fencing every file write was rejected: 098 adds no new concurrency protocol; it uses 097's fence around apply. The write residual is documented, and plan 100 owns per-chunk deletion fencing.

## Concurrency model

098 adds no lock, Lease, thread, queue, or new durable state beyond the existing recovery ledger, to which it adds one boolean field. It runs under plan 097's run Lease and fence: the session and CLI fence before transfer, before apply, and after apply before `export_completed`; `apply` fences once after preflight and before the first write when a fence is supplied. Plan 100 owns the local deletion pass and its per-chunk fences.

The write phase is not a transaction with a local editor. The run Lease does not lock the local filesystem; a remote file at a writable path overwrites a local edit, which is the existing export semantic. A local edit at a path the remote no longer has is left untouched and only reported as absent. A lease loss after the pre-write fence can let a stale holder finish remote-derived writes before the final fence; those writes are idempotent and the next holder re-applies them. `export_completed` is never recorded after a lost Lease. The no-follow ancestor check turns a concurrent directory-to-symlink swap into a failed export, not an escape.

**TLA+:** N/A for new concurrency. Plan 097's `LeaseContention` model covers the fence, expiry, and the fence-to-mutation residual used here. Plan 100's `LocalDeletion` model covers the deletion pass and its check-to-unlink window. 098 adds no model of its own.

## Dead code to remove

The dev agent MUST run its own sweep, not only verify the entries below: for every removed symbol, grep for siblings of the same kind (call sites still passing `entries=()`, tests that construct an empty `ExportArchive`, session and CLI tests that assert the zero-size success path, scripts that call `open_seed_stream`, docs that describe deletion as part of 098, and any `mkstemp` or path-based target join in the changed files). This list is a floor, not the set.

- `workspace/transfer.py:27-30` `ExportArchive.entries`.
- `workspace/transfer.py:85-87` `entries=()` and the zero-size return.
- `session.py:416-420` and `cli.py:229-230` `size_bytes == 0` success branches.
- `workspace/export.py:90` `plan.workspace.endswith(normalized)`.
- `workspace/export.py:62-65` path-based target join.
- `workspace/export.py:112-127` `mkstemp` and path-based `os.replace`.
- `workspace/export.py:79-80` the silent empty-archive return.
- `workspace/archive.py:116-125` `open_seed_stream` and `ArchiveStream` if `build_seed` replaces every caller.
- `workspace/archive.py:127-140` `build_tar` if no caller remains.
- `workspace/archive.py:72` `os.path.isfile` in `plan_local`.
- The old `_extract` `if not member.isfile(): continue` line that dropped non-regular members from the inventory. The new parse keeps them in `archive.members`; the write phase skips them by kind.

Sweep terms: `entries=()`, `size_bytes == 0`, `workspace.endswith`, `mkstemp`, `os.path.join(plan.workspace`, `open_seed_stream`, `build_tar`, `ArchiveStream`, and `record_export_completed` without a preceding fence.

## Assumptions

- Verified: `WorkspaceTransfer.seed` and `export` do not wait for the container, ignore the return code, and delete the pod in `finally` (`workspace/transfer.py:43-87`).
- Verified: `exec_stream` does not pass `binary=True`, does not close stdin, returns `0` unconditionally, and discards stderr (`cluster/gateway.py:460-505`).
- Verified: the pinned `WSClient` sets `subprotocol`, `close_channel` is a no-op unless the protocol is v5, and `returncode` reads the error channel and can raise (`kubernetes/stream/ws_client.py:63-80`, `:146-152`, `:283-305`).
- Verified: `ExportArchive.entries` is always `()` and `ExportMirror.apply` has no deletion path.
- Verified: `_extract` skips non-files and has the suffix filter; `_same` compares bytes only.
- Verified: `plan_local` follows a symlink-to-file and can include a nested `.git` file (`workspace/archive.py:65-84`).
- Verified: `ContainerStatus` has no `running` field and `PodState.phase` is the only readiness signal (`cluster/gateway.py:34-58`).
- Verified: `RecoveryLedger.LedgerEntry` has no `adopted` field (`recovery.py:39-65`).
- Verified: `ExportReport` has exactly `exported` and `detail` (`src/fabriek/plugin/contract.py:227-231`).
- Verified: `os.replace`, `os.mkdir`, `os.stat`, `os.unlink`, and `os.readlink` accept `dir_fd` on this machine; `O_NOFOLLOW` and `O_DIRECTORY` work; a `0000` file raises `EACCES` on open; `tarfile` accepts a 1024-zero-byte empty archive and raises on a zero-byte stream.
- Unverified: the target cluster negotiates `v5.channel.k8s.io` and the proxy or API server in front of it preserves the channel. A v4 or None subprotocol is an explicit `BackendCapabilityError`; the kind probe covers stdin EOF.
- Unverified: the transfer pod's Linux GNU tar emits a `./` root member, `./`-prefixed names, and two zero end-of-archive blocks. The structural check is strict on purpose; the kind probe confirms a real Linux capture.
- Unverified: the workspace root is writable, so the `.fabriek-staging-<uuid>` directory can be created under it. Same-filesystem placement is by construction; a different device is a hard `BackendConfigurationError`, and there is no cross-device copy fallback.
- Requirement: plan 100 consumes `SeedEntry(path, kind, mode, size, sha256, link_target)`, `SeedArchive(stream, entries, sha256, size_bytes)`, `ExportArchive.members`, `ExportArchive.valid`, and `LedgerEntry.adopted`. 098 does not create a separate baseline module and does not write a baseline.
- Accepted: a concurrent local editor can be overwritten by a remote file at a writable path; the run Lease does not lock the local filesystem.
- Accepted: an unreadable `0000` or `0111` target is rewritten on every export and is not idempotent.
- Accepted: a write-phase I/O failure can leave earlier files replaced; the export fails, `export_completed` stays unset, and a later export repairs.
- Accepted: the remote-deletion audit is in-memory and advisory in this plan; the CLI and a restarted session cannot produce it.

## Tests

- `tests/test_unit15_export_safety.py`: a seed snapshot built before a concurrent edit streams the old bytes and keeps the old digest; regular and symlink `SeedEntry` fields and modes; `plan_local` includes a symlink-to-file, a broken symlink, and a symlink-to-directory without following it; nested `.git` file, staging prefix, and state directory excluded from the seed; a GNU-shaped tar with `./`, `./src/`, and `./src/app.py` normalizes to `src` and `src/app.py`; a root-only tar is a valid empty inventory; a valid empty tar is allowed and a zero-byte stream raises; a mid-member truncation and a member whose data overlaps the zero blocks each raise; a member with trailing `/` normalizes; a Hypothesis property that `canonical_member` is idempotent for generated relative names and never returns an absolute path, a `..` segment, or a trailing slash; typed dir, symlink, FIFO, and device members count as present and are never written; seeded `keep.txt` and `gone.txt` with only `keep.txt` remote produces `absent == ("gone.txt",)` and leaves `gone.txt` on disk; a local edit at a path the remote provides is overwritten, and a local edit at a path the remote lacks is kept; `seed=None` produces `absent_available=False`; a nested `.git` member and a state-directory member are not written; a symlinked ancestor fails the whole export before any write and leaves the outside target untouched; a leaf symlink is replaced and its outside target is untouched; a directory or FIFO target fails the whole export before any write; `0444`, `0755`, `0000`, and `0111` round-trip; setuid, setgid, and sticky are stripped; a mode-only change is a write; an unreadable `0000` target is rewritten and the second export still reports `written=1`; a readable unchanged workspace returns `written=0` and `exported=False`; staging is under the workspace root, is excluded from the seed and export, is cleaned on success and on every failure, and a non-empty or out-of-workspace supplied staging directory raises; a fence failure after preflight writes nothing and cleans staging.
- `tests/test_unit15_transfer.py`: seed waits for Running before `exec_stream`; a readiness timeout raises; binary seed and export bytes are exact; stdin is closed; a non-zero, missing, `None`, or exception return code raises; stderr is in the error; export of a zero-byte stream raises; a valid empty tar returns `members=()` and `valid=True`; a truncated tar raises; `./` and `.` roots are skipped; trailing slash and typed members parse; no `entries` field.
- `tests/test_unit15_gateway.py`: `_pod_state` maps `state.running` to `ContainerStatus.running`; `wait_for_container_started` returns on Running, times out on Pending with `BackendTimeoutError`, and raises on a terminated container or a Failed pod; `exec_stream` passes `binary=True`, calls `close_channel(0)`, and writes stdout bytes unchanged; a v4 and a None subprotocol each raise `BackendCapabilityError` before stdin; the return-code helper covers `0`, non-zero, missing, `None`, and property exception, with stderr in the message.
- `tests/test_unit15_export.py`: update every `ExportArchive` construction to the members/valid shape; move every caller-supplied staging directory under the workspace root; apply with `seed=None`; writable paths narrow the apply; `.git` is not written; no `ExportReport` fields are added.
- `tests/test_unit15_session.py`: `_do_prepare` builds and stores the seed before `transfer.seed`; a transfer failure leaves no durable seed record and 097 quarantines; `_do_export` passes the seed and fence to apply; a fence failure before apply writes nothing; a fence failure after apply leaves no `export_completed`; a valid empty tar records completion with `written=0`; a seeded path absent from the remote is logged and not removed; an adopted session has no seed and removes no local-only path.
- `tests/test_unit15_cli.py`: export works with no seed and leaves a local-only file untouched; a valid empty tar succeeds with `wrote=0`; a zero-byte export prints `FAIL:` and leaves the ledger unset; the final fence failure prints `FAIL:` and no success line; `LeaseLostError` is a clean failure; the report prints `absent=unknown`.
- `tests/test_unit15_adoption.py`: an adopted session has `_seed is None`; export writes remote files and removes no local-only path; no baseline is created.
- `tests/test_unit15_recovery_cleanup.py`: `adopted` defaults to `False`; an old JSON without the key loads `False`; `True` round-trips; no 098 code path sets it `True`.
- `tests/test_unit15_workspace.py`: `plan_local` includes symlinks with `lstat`, excludes a nested `.git` file, the staging prefix, and the state directory, and `estimate_bytes` counts symlinks as zero.
- `tests/test_unit15_settings.py`: `transfer_ready_timeout_seconds` defaults to 120 and accepts an override; invalid values fail loudly.
- `tests/test_unit15_conformance.py`: the session returns the public `ExportReport` with only `exported` and `detail`; the local apply report is logged, not returned.
- `tests/test_unit15_concurrency_faults.py`: a fence failure before transfer, before apply, and after apply each leaves no `export_completed`; the pre-write fence failure writes nothing.
- `tests/test_unit15_docs.py`: README and CONCURRENCY state that 098 performs no local deletion reconciliation, plan 100 owns deletion, `.git` and the state directory are excluded, apply is no-follow, and v4 is an explicit error.

## Verification plan

1. Focused: `pytest tests/test_unit15_export_safety.py tests/test_unit15_export.py tests/test_unit15_transfer.py tests/test_unit15_gateway.py tests/test_unit15_session.py tests/test_unit15_cli.py tests/test_unit15_adoption.py tests/test_unit15_recovery_cleanup.py tests/test_unit15_workspace.py tests/test_unit15_settings.py tests/test_unit15_conformance.py tests/test_unit15_concurrency_faults.py tests/test_unit15_docs.py -q`.
2. Full non-Docker: `pytest tests/ -m "not docker" -q`.
3. ASCII: `python3 tools/check_no_em_dash.py`, `tests/test_repo_ascii.py`, `git diff --check`.
4. Source scan: no `entries=()`, no `size_bytes == 0`, no `workspace.endswith`, no `mkstemp`, no path-based `os.path.join(plan.workspace`, no `open_seed_stream` or `build_tar` call site, every `stream(` call in `exec_stream` has `binary=True`, every `record_export_completed` has a preceding fence, every `exec_stream` in `WorkspaceTransfer` has a readiness wait, no `os.unlink` and no `shutil.rmtree` outside the staging directory in `workspace/export.py`, and `ExportReport` still has exactly two fields.
5. Kind probe when a cluster is available: a real `tar -c` capture with a `./` root and `./` names; a binary file export is byte-identical; a nested `.git` file and the state directory are absent from the remote tar; a seeded path deleted remotely is reported absent and the local copy remains; a local edit is preserved when the remote lacks the path and overwritten when the remote has it; the staging directory is created under the workspace root, excluded from the seed and export, and cleaned; a v5 stdin EOF completes; a v4 server is refused before stdin; a Pending container fails with the readiness bound; a `0000` and `0111` file round-trip.
6. POSIX note: the no-follow apply path requires POSIX file-descriptor APIs. Windows runs under WSL2 per the plugin README.

## Out of scope

- Plan 097's Lease protocol, heartbeats, fence, prepare/quarantine, gateway factory, and `LeaseContention` model.
- Plan 099's egress proxy wiring and prune.
- Plan 100's durable seed baseline, local deletion pass, adopted no-baseline path, `PvcState.uid`, `LedgerEntry.pvc_uid`, baseline cleanup, migration rule, and `LocalDeletion` model.
- Deleting a local path that the remote inventory lacks, or any local-only path. Export still replaces a writable path that the remote provides, which is the export operation, not local deletion reconciliation.
- Atomic multi-file export or a transaction across the write phase.
- Changing the public `fabriek.plugin` contract, including `ExportReport`.
- Windows-native path handling.

## Sequencing

1. Land plan 097 first: Lease, fence, prepare/quarantine, gateway factory, CLI ordering.
2. Land this plan second on top of 097's fence call sites and gateway factory. 098 owns `SeedArchive` and `SeedEntry` in `workspace/archive.py`, `ArchiveMember` and `ExportArchive` in `workspace/transfer.py`, the no-follow apply path in `workspace/export.py`, and `LedgerEntry.adopted` in `recovery.py`.
3. Land plan 099 after 098; it uses the transfer readiness and does not overlap 098's files.
4. Land plan 100 after 098; it consumes `SeedEntry`, `SeedArchive`, `ExportArchive.members`, `ExportArchive.valid`, and `LedgerEntry.adopted`, and owns the baseline, deletion, migration, and the 097 prepare-promotion check. 100 supersedes `ExportApplyReport` and `apply(..., seed=...)` with `MirrorReport` and `apply(..., baseline, fence)`; 100 updates 098's `gone.txt` test from "left on disk" to deleted. Until 100 lands, 097's missing-baseline path quarantines the crash-window PVC; 098 does not provide a baseline.
5. 097's prepare-promotion sentence now names plan 100 for the seed baseline; 097's dev agent must not import a baseline from 098. This is a cross-plan wording note for the 097 and 100 owners, not a 098 deliverable.
6. Do not merge without explicit instruction.

## Decisions (recorded ready)

1. 098 performs no local deletion reconciliation; it replaces only writable paths the remote provides and reports absent seeded paths. Plan 100 owns every local deletion, the durable baseline, the adopted path, and the deletion model.
2. The seed is one in-memory tar snapshot built before the transfer, with `SeedEntry(path, kind, mode, size, sha256, link_target)` and `SeedArchive(stream, entries, sha256, size_bytes)`.
3. Regular files are read once into the buffer that is hashed and streamed; symlinks are archived as links with their exact targets and are never followed.
4. `plan_local` uses `lstat`, includes regular files and symlinks, does not follow symlinked directories, and excludes `.git` at any depth and the state directory.
5. One validated parse produces typed members; the `./` and `.` root is skipped, trailing slash is removed, duplicates and `..` are rejected, and a valid empty tar is allowed.
6. A zero-byte stream, an unparseable stream, a missing end-of-archive marker, trailing garbage, and member data overlapping the zero blocks are invalid.
7. Only regular files are written; directory, symlink, FIFO, device, and other members count as present and are never materialized.
8. Validation and preflight complete for the whole archive before the first workspace write; staging is under the workspace root, is excluded from every seed and export, and is cleaned in `finally`.
9. The write path uses directory fds with `O_NOFOLLOW | O_DIRECTORY`, `O_CREAT | O_EXCL | O_NOFOLLOW`, and `os.replace` with source and destination dir fds; a leaf symlink is replaced, an ancestor symlink fails the export.
10. Safe mode is `mode & 0o777`; setuid, setgid, and sticky are stripped; `_same` compares digest, full permission bits, and size; a `0000` or `0111` target is rewritten.
11. `.git` at any depth and the state directory are excluded from seed, export tar, inventory, and writes.
12. The remote-deletion audit is a plugin-local `ExportApplyReport`; it reports absent seeded paths and never deletes; the public `ExportReport` is unchanged.
13. The session keeps the seed in memory, fences before transfer, before apply, before the first write, and after apply; a fence loss never records `export_completed`.
14. The CLI exports with no seed, leaves local-only files, prints `absent=unknown`, and has no zero-size success branch.
15. Transfer containers must reach Running within `transfer_ready_seconds`; the wait raises `BackendTimeoutError` on the bound and `BackendExecutionError` on a terminated container.
16. `exec_stream` is binary, requires v5, closes stdin with `close_channel(0)`, and surfaces a missing, `None`, raising, or non-zero return code with stderr.
17. `LedgerEntry.adopted` exists with default `False`; 098 never writes it; plan 100 owns the durable never-clear rule and preserves any earlier true value.
18. No baseline is required for a safe export; pre-098 runs keep all local files, and 098-seeded runs exported by the CLI report the audit as unavailable.
19. The no-follow write path is POSIX-only and the staging directory must be under the workspace root; both are strict failures, not fallbacks.

## Review findings (recorded ready)

Rounds 1 and 2 reviewed the pre-simplification scope (a baseline module plus local deletion). Their still-relevant technical decisions are folded into the Design and the Round 3 table below; findings tied to the removed baseline or deletion are moved to plan 100. The old finding-by-finding tables are not carried forward because they described behavior this plan no longer contains.

### Round 3 simplification

The Round 3 reviews blocked the previous text. This revision applies the approved simplification: remove local deletion reconciliation from 098 and move it to plan 100. Every Round 3 blocker is resolved by that removal or by a change recorded here.

| Round 3 finding | Disposition in this revision |
| --- | --- |
| A real `tar -c -C <dir> .` emits a `./` root member and the normalizer rejects it. | Fixed in 098: `canonical_member` skips the raw root; a root-only tar is a valid empty inventory. Tested with GNU-shaped members. |
| Baseline symlink identity cannot be represented. | Removed from 098. `SeedEntry` carries `kind` and `link_target` for plan 100's baseline; 098 never compares baseline identity. |
| `pvc_uid` has no source in `PvcState` or `LedgerEntry`. | Removed from 098. Plan 100 adds `PvcState.uid` and `LedgerEntry.pvc_uid`. |
| Adopted no-baseline is contradictory. | Removed from 098. Plan 100 owns the adopted-empty baseline and the apply-only path. 098 has no adopted export branch. |
| `ExportReport` cannot gain deleted, preserved, and skipped fields. | Fixed in 098: `ExportApplyReport` is plugin-local and has no deleted, preserved, or skipped fields; the public `ExportReport` keeps exactly `exported` and `detail`. |
| A normal close or reap leaves an orphan baseline. | Removed from 098. Plan 100 owns baseline lifecycle and cleanup. |
| Pre-098 preserved runs have no baseline and no migration path. | Fixed in 098: the export removes no local-only path, so pre-098 runs export safely and keep all local files; no baseline is required. Plan 100 owns the later migration rule. |
| The local edit check is check-then-unlink. | Removed from 098. Plan 100 owns the deletion pass and its accepted check-to-unlink window. |
| v4 negotiation is not detected and `close_channel(0)` silently no-ops. | Fixed in 098: `exec_stream` checks `resp.subprotocol` before stdin and raises `BackendCapabilityError` for v4 or None; `close_channel(0)` is called only after the v5 check. |
| Empty tar, `state_dir` exclusion, nested `.git` writes, staging versus target temps, FIFO/device writes, and `_same` for unreadable modes are contradictory or untested. | Fixed in 098: valid empty tar is distinct from zero-byte; state directory, `.git` at any depth, and the staging prefix are excluded from seed, export, and writes; staging is under the workspace root with preflight and `finally` cleanup; directory/FIFO/device targets fail before any write; `0000`/`0111` are rewritten and tested. |

### Remaining findings and deferrals

| Item | Status |
| --- | --- |
| Local deletion pass, durable baseline, adopted no-baseline, orphan cleanup, `pvc_uid`, check-to-unlink window, deletion TLA model. | Deferred to plan 100. 098 has no code path for any of them. |
| 097's prepare-promotion from a complete baseline. | Deferred to plan 100, which supplies the baseline check. Until 100, 097's missing-baseline path quarantines the crash-window PVC. 098 does not provide the baseline. |
| 097's fence before each delete chunk. | Deferred to plan 100's deletion pass. 098 uses the fence before transfer, before apply, before the first write, and after apply. |
| 100's Files entry that sets `ExportArchive.valid` and `members`. | 098 establishes both fields and the validated parse; 100 consumes them and adds the deletion tests. The 100 owner should read its entry as consuming the typed inventory, not building a second parser. |
| 097's Evidence, ledger contract, prepare design, and Round 3 handoff name 098 as the owner of `pvc_uid`, the seed baseline, and baseline content digests. | 098 provides the `SeedEntry` and `SeedArchive` digests but not `pvc_uid` or the durable baseline; the approved simplification assigns those to plan 100. 097's owner must update the ownership references to plan 100. |
| 097's Round 3 handoff asks 098 to align its crash-state sentence with 097's promote rule. | The promote rule is plan 100's; 098's sentence is the interim quarantine with no baseline. 097 and 100 owners record the handoff; 098 has no promote code. |
| 097's cross-plan handoff requires 098's crash-state test to assert the promote rule for `prepared=False` with a complete baseline. | The baseline and the promote rule are plan 100's; 098 has no baseline and cannot assert the promote test. 100's `test_unit15_seed_quarantine.py` owns it, and 097's handoff text must name plan 100. |
| 097's `_persist_ledger` also writes `adopted`, while 098 assigns the durable rule to plan 100. | The field has one durable rule: never clear a true value. Plan 100's `entry.adopted = entry.adopted or self._adopted` preserves 097's earlier write. 098 never writes it. |
| 100's status was BLOCKED pending 098's approved simplification. | This revision is that approval; 100 is now APPROVED and unblocked. 098 does not edit 100. |

All remaining work is either out of scope by design or explicitly assigned to plan 100. No open finding requires a change to this plan before implementation.

### Post-approval cross-plan edits (2026-12-10)

Plan 100's assumptions review required three cross-plan edits: 098 now creates `workspace/safefs.py` with the write primitives, the canonicalizer drops interior `.` segments, and Sequencing item 4 records that 100 replaces `ExportApplyReport`/`apply(seed=...)` with `MirrorReport`/`apply(baseline)`. These are recorded here and were not part of 098's approved review rounds.
