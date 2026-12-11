# Concurrency and lifecycle model

This document is the normative description of how the plugin coordinates one
run across processes and machines. The public `fabriek.plugin` contract is
unchanged.

## Run key

The run key is `(cluster_id, namespace, run_id)`. `run_id` is the checkpoint
thread ID from `BackendOpenRequest.run_id`; a resumed run reuses it and a fresh
run gets a new one. `cluster_id` is
`sha256(api_server_url, ca_data, cluster_name)[:16]` read from the resolved
kubeconfig, so a ledger written against another cluster cannot be confused with
this one. There is no workspace scope hash, no `run_scope`, and no
`fabriek.io/scope` label.

Names are normalized to 63 characters or fewer. Long run IDs, session IDs, and
profile labels are hashed. Lease names are `fk-lock-run-<run>` and
`fk-lock-profile-<profile>`; the reference is `fk-runref-<run>-<session>`, with
the session hashed when the combined length exceeds 63. An empty run ID or one
containing path separators or control characters is rejected before any
Kubernetes resource is created. The ledger filename is a hash of the run ID, not
the raw value.

## Run Lease (LeaseGuard)

The run Lease is a `coordination.k8s.io/v1` Lease in the operator namespace and
is the cross-machine authority. `LeaseGuard` acquires it, renews it, and
releases it:

- `holderIdentity` is a fresh nonce (`new_holder("run")`), never a PID and
  never the run ID alone.
- Acquire treats a 409 or a stale `resourceVersion` as a conflict to retry,
  bounded by `lease_acquire_timeout_seconds` with bounded exponential backoff
  and jitter capped at one second.
- Takeover is allowed only when the Lease is provably dead. A malformed
  `renewTime` reads as live, so a corrupt Lease is never taken over.
- The Lease carries `fabriek.io/epoch` in `metadata.annotations`. A create is
  epoch 1; a takeover writes the stored epoch plus one; a same-holder,
  unexpired acquire keeps the stored epoch; renew never increments.
- Renew and release use `resourceVersion` compare-and-swap and retry a stale
  version once before failing with `LeaseLostError`. Release happens only while
  the holder token still matches; an absent Lease is success.
- A lost Lease sets `LeaseGuard.lost` and raises `LeaseLostError`; the session
  refuses further mutation, preserves the PVC and ledger, and fails with a
  retryable error.
- Defaults: 30 second duration, 10 second renewal, 75 second acquire timeout.

The Lease is held from `prepare` through `close`.

## Profile Lease (ProfileSupervisor)

`ProfileSupervisor` is the only owner of the profile Lease. It serializes proxy
ensure, run-reference publication, run-reference generation, and activation
for one egress profile. It is held only for those bounded steps, never for the
length of a run. `profileGeneration` is a hash of the profile settings, the
proxy image, and the proxy configuration. `EgressProxyInstaller.check_generation`
rejects a generation change while a live run reference still names the current
stack, with a retryable error.

`ensure(profile, reference)` requires a run fence and runs the pinned sequence:
proxy ensure, `assert_live()`, publish, set generation, check generation,
`assert_live()`, activate. The profile heartbeat runs through proxy readiness,
so a profile Lease that expires during a long readiness wait raises
`LeaseLostError` before publish or activate. On any failure it drains and
deletes only a published reference, stops the heartbeat, releases the profile
Lease, and re-raises.

`hold(profile_label)` takes no run fence and returns a `ProfileLeaseHandle`
whose `assert_live()` a caller checks before each delete. Prune takes the
profile Lease this way, one candidate at a time, and deletes a proxy stack only
when no live reference names the profile, no unexpired run Lease is selected by
`fabriek.io/run` (the profile Lease carries no `fabriek.io/run` label, so it
never self-matches), and no unfinished Job carries the candidate profile. An
unfinished Job with `fabriek.io/run` but no `fabriek.io/profile` label
preserves every stack. Prune deletes only the discovered resource names, in the
order ConfigMap, Service, Deployment, and treats a 404 as success. It never
prunes from a configured-profile snapshot. There is no per-profile
NetworkPolicy to delete.

## Run references (RunReferenceStore)

One ConfigMap per run and session declares that the run is using an egress
profile. It is labelled for role, run, session, and profile. Data carries
`state`, `expiresAt`, `profileLabel`, `profileGeneration`, `clusterId`, `runId`,
`sessionId`, and `ownerToken`. The TTL is 120 seconds and renewal runs every 30
seconds. Reference states are `preparing`, `active`, `draining`, and `deleted`;
every state change goes through `transition()`, which rejects an invalid move.

A reference is not a lock. A 409 on a patch or delete is retried once by
re-reading the ConfigMap and retrying with the fresh `resourceVersion`. The
`ReferenceHeartbeat` renews only `expiresAt`; it never recreates a missing
ConfigMap. A renewal failure marks the reference lost only after `is_live()`
confirms the reference is gone, and a later prepare re-publishes it under the
profile Lease. A reference loss never raises `LeaseLostError`.

## Command serialization (CommandQueue)

`CommandQueue` serializes `prepare`, `provision`, `execute`, `export`, and
`close` in the order Fabriek issues them, so at most one Job is active and the
session never reads a moving workspace. A concurrent `prepare` is refused, and
an overlapping `execute` is refused loudly rather than creating a second active
Job. `cancel` is a priority command that bypasses the queue: it deletes the
active Job and the in-flight `execute` raises `BackendCancelledError`.

`RunSupervisor` owns the command queue and the lifetimes of two daemon
heartbeat threads. `LeaseHeartbeat` renews the run Lease on its own thread and
its own gateway; a renewal failure calls `check()` once, so a transient failure
does not mark the Lease lost while a definitive loss does. `ReferenceHeartbeat`
renews only the run-reference ConfigMap. Renewal is independent of the command
queue and the asyncio loop, so a long synchronous archive or transfer cannot
starve it.

A live `Fence` checks the shared lost event and calls `lease.check()` immediately
before every destructive call. The fence is a best-effort guard, not a
distributed transaction: a holder can pass the fence and then lose the Lease
before the API call lands. A stale holder can delete an adopted active Job or,
through `reset`, a PVC; those losses are real and the reaper does not repair
them. Other deletes are re-creatable and are label-scoped to the run/session.

Export uses the same run Lease and fence: the session and the CLI fence
before the transfer, inside `apply` after preflight and before the first
workspace write, before each 64-path deletion chunk and once after the last
delete, and again after the export before `export_completed` is recorded. A
fence failure before the write phase cleans staging and writes nothing; a fence
failure after the write phase leaves the already replaced files in place, does
not record `export_completed`, emits `export_partial` with the report so far,
and the next export re-applies them. A final-fence failure after a complete
pass emits `export_partial` with the complete report before re-raising. The
write phase is not a transaction with a local editor: the run Lease does not
lock the local filesystem, so a remote file at a writable path can overwrite a
local edit.

Local deletion reconciliation is the only path that removes a local seeded
path, and it requires a complete durable baseline, a validated remote
inventory, a canonical path absent from that inventory, a declared writable
root, no `.git` component, and an unchanged local object. Two windows are
accepted and not claimed away: Window 1, a holder can pass a fence, lose the
Lease, then execute up to 64 unchanged unlinks and the final fence; Window 2,
a local editor can save a new version between the final `stat`/`readlink` and
the `unlink`. The pass never claims atomicity, never recurses, and never
follows a symlink. No new lock is added; the baseline is durable recovery
state, not a lock, and the CLI export takes the same `LocalWorkspaceGuard` so a
CLI export cannot rewrite a checkout held by another live session. The
no-follow ancestor check turns a concurrent directory-to-symlink swap into a
preserved path rather than an escape outside the workspace.

`LocalWorkspaceGuard` is the local workspace guard: a same-machine advisory
lock keyed by the resolved (realpath) workspace path, held from `prepare`
through `close`. It stops two local processes from mutating one checkout. It is
not the cross-machine authority and writes no PID. The lock lives in
`FABRIEK_LOCK_DIR` when set, otherwise `~/.cache/fabriek/locks`; the directory
is created mode 0700 and lock files are mode 0600. A stale lock file is
harmless because the lock is `fcntl.flock` on the open descriptor.

## Cancellation reconciliation

The business rules say an in-flight `execute` raises `BackendCancelledError`
when cancellation wins, while the public conformance seam and the shared engine
both require `execute` to finish. This plugin raises `BackendCancelledError` and
the conformance seam tolerates that raised cancel (`run_conformance` treats it
as a completed cancellation probe). A cancelled Job is never reported as
success, including when the container reached exit code 0 as cancellation was
observed.

## Recovery ledger and adoption

The ledger is keyed by run ID and records `schema_version`, `cluster_id`,
`settings_hash`, namespace, session, entry, PVC name, workspace, the full
workspace policy, resource names, the active Job, export state, abandonment,
and the prepared/quarantine markers. It records no credential, token,
kubeconfig body, command text, or step environment value. The ledger is
recovery state, not a lock.

The ledger is saved with `prepared=False` before seeding; after a successful
seed the PVC annotation `fabriek.io/prepared` is written and only then is the
ledger saved with `prepared=True`. A seed or annotation failure writes
`fabriek.io/quarantine=<run>` best effort and saves `quarantine=True`. The
annotation wins over every prepared signal, and a legacy `prepared=None` entry
is unknown, never reset-eligible on the strength of `False`. A quarantined PVC
is preserved; only `workspace reset --run` deletes it, and the error names that
command.

A ledger from another cluster or with a different settings hash is refused for
cleanup and export. Recovery takes the run Lease first, then:

- adopts an active Job recorded for the run without creating a second Job;
- reaps full-identity resources when a successful export or explicit
  abandonment is recorded, bounded by `orphan_timeout_seconds`;
- preserves a PVC that may hold unexported changes and directs the operator to
  `workspace export` or `workspace abandon`.

Reaping deletes only resources matching the full run, session, and role
selector; a label-only selector is forbidden. An incomplete selector set never
returns an empty tuple.

## Reset

Reset is manual and preservation-aware. Enumerate each old run resource set,
require a successful export, a recorded abandonment, or an explicit quarantine
marker before deleting it, delete resources in cleanup order, and remove the
old ledger last. A run with a preserved PVC and no export, abandonment, or
quarantine blocks reset loudly. `reset` without `--run` takes an exclusive
`reset.lock` at `<state_dir>/fabriek-kubernetes/locks/reset.lock` (not the
local-guard lock directory) and scans the ledger directory, one entry at a
time, so there is no persistent index to go stale. A fence is checked before
every delete, and a missing fence refuses to delete at all.

## Concurrency model (TLA+)

`tests/tla/LocalDeletion.tla` and `.cfg` model the local deletion pass: two
contenders, per-actor `fenced`, `observed`, and `deletedBy` state, a user edit,
the modelled delete (which requires an observed fence and a seeded observation
but not a current holder), and `CompleteExport` (which requires the current
holder, an unexpired Lease, and a matched fence epoch). Invariants: `TypeOK`,
`AtMostOneRunHolder`, `NoDeleteWithoutObservedFence`,
`NoDeleteWithoutSeededObservation`, and `NoSuccessAfterActualLeaseLoss`. The
model deliberately does not claim no-delete-after-loss or no-edited-delete.

`tests/tla/LeaseContention.tla` and `.cfg` model one run Lease, two contenders,
a conflict counter, expiry, a per-actor `fenced` set, prepare/execute/export,
a profile Lease, and a destructive delete. Invariants: `TypeOK`,
`AtMostOneRunHolder`, `NoSuccessAfterActualLeaseLoss`,
`NoDeleteWithoutObservedFence`, and `ProfileSerialized`. The model shows that
a delete is preceded by an observed fence by some actor; it does not prove the
deleting actor is the current holder, and it accepts the residual window. It is
single-run: it does not model cross-run profile contention, profile expiry, or
the no-run prune holder. Profile expiry is unit-tested. Verify with the TLA+
tools jar (not the TLC 2.15 `tlacli` jar); the cfg keeps
`CHECK_DEADLOCK FALSE`.
