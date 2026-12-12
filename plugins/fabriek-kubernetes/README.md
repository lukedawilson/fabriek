# fabriek-kubernetes

An external Kubernetes/AKS execution backend for Fabriek. It implements the
public `fabriek.plugin` provider and session contract and runs pipeline steps
as Kubernetes Jobs in an operator-supplied namespace.

## Install

Install the wheel from your private registry or from source, then list the
extension in `pipeline.yaml`:

```yaml
extensions:
  - fabriek_kubernetes.extension:KubernetesExtension
```

Select the backend with `--backend kubernetes`.

## backend_config

Required keys:

- `kubeconfig` or `kubeconfig_content` (exactly one)
- `namespace`
- `storage_class`
- `image` (digest-pinned)
- `transfer_image` (digest-pinned)

Optional keys: `context`, `workspace_size`, `workspace_mount_path`,
`service_account`, `image_pull_secrets`, `cpu_request`, `cpu_limit`,
`memory_request`, `memory_limit`, `ephemeral_storage_request`,
`ephemeral_storage_limit`, `job_timeout_seconds`, `provision_timeout_seconds`,
`transfer_timeout_seconds`, `transfer_ready_timeout_seconds`,
`log_idle_seconds`, `cleanup_timeout_seconds`,
`orphan_timeout_seconds`, `lease_duration_seconds`, `lease_renew_seconds`,
`lease_acquire_timeout_seconds`, `reference_ttl_seconds`,
`reference_renew_seconds`, `drain_timeout_seconds`,
`proxy_ready_timeout_seconds`, `egress_profile`, `egress_profiles`,
`proxy_image`, `proxy_port`, `workspace_retention`, `commit_archive`, and
`labels`.

The resource keys (`cpu_request`, `cpu_limit`, `memory_request`,
`memory_limit`, `ephemeral_storage_request`, `ephemeral_storage_limit`) size
the step Job containers; transfer pods and the egress proxy keep a smaller
fixed footprint. `labels` are merged into the metadata labels of every rendered
resource. `workspace_retention` is `delete` (default) or `keep`: `keep`
preserves the whole run resource set at close for investigation. When
`commit_archive` is enabled the plugin selects the exact-commit archive only for
a clean worktree on a full commit with a public GitHub HTTPS remote; otherwise
it records `seed_source_selected` with `source=local` and streams the local
filtered archive. Nothing is dropped silently.

The plugin never reads `KUBECONFIG`, `os.environ`, a worker environment, or a
Fabriek control-plane token. Credential values never appear in logs or errors.

## Egress proxy

A target-bearing egress profile requires a digest-pinned `proxy_image`; a
per-profile `proxy_image` override is validated the same way. There is no
fallback to the step image: the proxy image must contain the Fabriek package
and a Python runtime, because the Deployment runs
`python3 -m fabriek.core.execution.egress_proxy`. A profile with no targets
(the default `deny`) has no proxy image, no Deployment, and no proxy
environment.

The proxy Deployment mounts `policy.json` from a ConfigMap at
`/etc/fabriek-proxy` read-only and an `emptyDir` at `/var/run/fabriek-proxy`
for the enforcement event file. `proxy_ready_timeout_seconds` (default 120)
bounds the readiness wait for the current Deployment generation under the
profile Lease; readiness requires `observed_generation` at least the
Deployment generation, at least one updated replica, and at least one
available replica.

One `image_pull_secrets` list covers the step, transfer, and proxy images.

### Upgrade note

`settings_hash` includes the top-level `proxy_image` unconditionally and any
per-profile `proxy_image` override. Adding either changes the hash for every
preserved run in that configuration, including `deny` runs that need no proxy.
Export or abandon every preserved run with the old configuration before
changing it. Reset is not a recovery path for an unexported run: it requires a
recorded export or abandonment and otherwise loses the workspace. If the
configuration has already changed, restore the old configuration or delete the
ledger and preserved PVCs, accepting the data loss. The plugin never silently
accepts a mismatched ledger.

## Concurrency

The run key is the checkpoint thread ID from `BackendOpenRequest.run_id`. A
`coordination.k8s.io/v1` Lease is the cross-machine authority; a same-machine
local workspace guard keyed by the workspace path prevents two local processes
from mutating one checkout. The profile Lease serializes proxy ensure,
run-reference publication, activation, and prune. A run-reference ConfigMap
declares that a run is using an egress profile. Session lifecycle operations are
serialized through one command queue, so at most one Job is active. There is no
workspace scope hash, no `run_scope`, and no `fabriek.io/scope` label. The full
model is in `CONCURRENCY.md`.

The local workspace guard uses the canonical (realpath) workspace path and
writes no PID. Its lock lives in `FABRIEK_LOCK_DIR` when that environment
variable is set (an absolute path), otherwise `~/.cache/fabriek/locks`. The
directory is created mode 0700, lock files are mode 0600, and the directory is
never removed automatically; a stale lock file is harmless because the lock is
`fcntl.flock` on the open descriptor. The guard is a same-machine guard only.

## Workspace lifecycle

`prepare` seeds one ReadWriteOnce PVC from a filtered local archive and applies
one per-run NetworkPolicy. The seed is one exact in-memory tar snapshot taken
before the transfer starts: every regular file is read once with `O_NOFOLLOW`
into the buffer that is hashed and streamed, and every symlink is captured as a
link with its exact target and never followed. The seed excludes `.git` at any
depth, the plugin staging prefix at the workspace root, and the state
directory.

Every transfer waits for its transfer container to reach Running within
`transfer_ready_timeout_seconds` (default 120) before it streams. `exec_stream`
uses the binary channel, requires the `v5.channel.k8s.io` exec subprotocol, and
raises an explicit capability error for a v4 or missing protocol before any
stdin write. After stdin EOF it closes the stdin channel, surfaces a missing or
non-zero remote exit status with the bounded stderr text, and never treats a
zero-byte or corrupt archive as success.

`export` streams the claim back, validates one typed remote inventory, and
applies only regular files under the policy's declared writable paths through
a no-follow directory-descriptor write path: staging is under the workspace
root, every target is preflighted, and a same-filesystem rename replaces the
target name. A leaf symlink is replaced without following it, and a symlinked
ancestor fails the whole export before any write. Directories, symlinks,
FIFOs, devices, and other non-file members are recorded as present but never
materialized. `.git` at any depth and the state directory are excluded from the
seed, the export tar, the inventory, and the write path.

After the write phase `export` performs local deletion reconciliation against
the durable seed baseline. A seeded regular file or symlink is deleted only
when all of these hold: the remote archive validated, the baseline is complete
and matches this claim, the path is absent from the validated remote inventory,
it is inside a declared writable root, it has no `.git` component at any depth,
it is outside the plugin state directory, and the local object is unchanged
since seeding. A local edit, a permission-bit change, a retargeted or swapped
symlink, a new local file, a directory, a FIFO, a socket, and a device are all
preserved and reported with a reason. Deletion never recurses and never
follows a symlink. `close` deletes run resources only after a successful
export, when no Job has started, or after explicit abandonment; otherwise the
full run resource set is preserved and recorded in the ledger.

## Local deletion reconciliation

The durable seed baseline lives under the plugin state directory at
`<state_dir>/fabriek-kubernetes/baselines/<sha256(run)>/<sha256(session)>.json`.
It records the exact seed archive digest and size plus each seeded path, kind,
mode, size, digest, and symlink target; writes are atomic with `fsync` and mode
0600. The session and the operator CLI must use the same state directory: the
session uses `BackendOpenRequest.state_dir`, the CLI uses `--state-dir` or the
`~/.fabriek/state` default. A different directory is a missing baseline, which
refuses export. The claim identity includes the run, session, entry,
namespace, cluster id, settings hash, realpath workspace, PVC name, and the
live PVC UID read under the run Lease. A PVC recreated with the same name but a
new UID refuses export, abandon, cleanup, reaper, and reset.

The export writes before it deletes. The deletion pass fences before each
chunk of at most 64 candidate paths and once after the last delete. Two
windows are accepted and not claimed away: a holder can pass the fence, lose
the Lease, and still execute up to 64 unchanged unlinks before the next fence;
and a local editor can save a new version between the final `stat`/`readlink`
and the `unlink`. The run Lease does not lock the local filesystem.

### Migration from a preserved run without a baseline

A preserved run written before local deletion reconciliation has no baseline.
Export refuses before any remote exec or local write with a message naming the
run and the state directory. The operator actions, in order:

1. Preferred: before deploying this version, run `workspace export --run <id>`
   or `workspace abandon --run <id>` with the previous plugin for every
   preserved run.
2. After upgrade, `workspace abandon --run <id>` is allowed without a baseline
   because it deletes the claim without exporting. Reset stays refused until
   the run is exported or abandoned.
3. There is no one-time baseline adoption for a non-adopted pre-upgrade run.
   An adopted pre-upgrade run (`adopted=True` in the ledger) is not refused: its
   first export writes a durable empty adopted baseline and deletes nothing
   locally.

### Transfer image requirement

`transfer_image` must provide GNU tar. The structural inventory check expects
the `./` root member and the two zero end-of-archive blocks GNU tar writes, and
rejects a truncated stream, a member whose data overlaps the padding, and a
stream with no end marker. The plugin runs on POSIX; Windows-native path
handling is unsupported and Windows users should run under WSL2 with the repo
on the WSL filesystem.

## Recovery

The plugin keeps a small JSON ledger under the state dir, keyed by run ID and
guarded by the cluster identity and a settings hash. The hash covers the
namespace, images, storage, retention, and the resolved `egress_profiles`
target sets, so changing any of them refuses a preserved run: export or
abandon preserved runs under the old configuration before changing it. A later
attempt adopts an
active Job for the same work instead of creating a second one, or reaps
full-identity resources within the bounded orphan timeout when a successful
export or explicit abandonment is recorded. `workspace export` re-adopts a
preserved PVC, exports it, then deletes the preserved resources; `workspace
abandon` records abandonment and deletes them without an export. Reset is manual
and preservation-aware.

## Reset

Reset is manual and preservation-aware. `fabriek-kubernetes reset` (add
`--run <id>` to target one run) deletes a run's resources only after a
successful export or a recorded abandonment and removes its ledger last; a
preserved PVC with no export or abandonment makes reset fail loudly and keeps
the resource set.

## Trust boundary

The plugin is trusted in-process code with the operator's privileges. Execution
pods are isolated by Kubernetes security controls and the egress boundary; the
plugin API does not sandbox the plugin itself.

## Extraction checklist

The staging package under `plugins/fabriek-kubernetes/` is temporary. Moving
the package, its `tests/test_unit15_*.py` files, `tests/support/unit15_fake_gateway.py`,
and this README into the private repository is a required extraction step; no
Fabriek core source file moves.

## Version support

The plugin declares Fabriek 2.x support and public plugin API major 1. It is
installed and versioned independently from Fabriek.
