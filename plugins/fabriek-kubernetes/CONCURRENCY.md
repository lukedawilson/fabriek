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

- `holderIdentity` is the session ID plus a random nonce, never the run ID.
- Acquire treats a 409 conflict as "someone else holds it" and takes over an
  expired Lease only after `renewTime + leaseDurationSeconds` plus a bounded
  five second skew.
- Renew and release use `resourceVersion` compare-and-swap. Release happens
  only while the holder token still matches.
- A lost Lease sets `LeaseGuard.lost`; the session refuses further mutation,
  preserves the PVC and ledger, and fails with a retryable error.
- Defaults: 30 second duration, 10 second renewal, 75 second acquire timeout.

The Lease is held from `prepare` through `close`.

## Profile Lease (ProfileSupervisor)

The profile Lease serializes proxy ensure, run-reference publication, run
reference activation, and proxy prune for one egress profile. It is held only
for those bounded steps, never for the length of a run. `profileGeneration` is
a hash of the profile settings, the proxy image, and the proxy configuration.
`EgressProxyInstaller.check_generation` rejects a generation change while a
live run reference still names the current stack, with a retryable error.

Prune takes the profile Lease and deletes a proxy stack only when no live
reference names the profile and no run Lease is held. It never prunes from a
configured-profile snapshot, and it deletes the profile NetworkPolicy last.

## Run references (RunReferenceStore)

One ConfigMap per run and session declares that the run is using an egress
profile. It is labelled for role, run, session, and profile. Data carries
`state`, `expiresAt`, `profileLabel`, `profileGeneration`, `clusterId`, `runId`,
`sessionId`, and `ownerToken`. The TTL is 120 seconds and renewal runs every 30
seconds. Reference states are `preparing`, `active`, `draining`, and `deleted`;
every state change goes through `transition()`, which rejects an invalid move.

A reference is not a lock. A 404 or 409 on renewal means the reference was
deleted or replaced; the run re-acquires the profile Lease, recreates the
reference, and rechecks the stack generation.

## Command serialization (CommandQueue)

`CommandQueue` serializes `prepare`, `provision`, `execute`, `export`, and
`close` in the order Fabriek issues them, so at most one Job is active and the
session never reads a moving workspace. A concurrent `prepare` is refused, and
an overlapping `execute` is refused loudly rather than creating a second active
Job. `cancel` is a priority command that bypasses the queue: it deletes the
active Job and the in-flight `execute` raises `BackendCancelledError`.

`RunSupervisor` starts background renewal tasks for the run Lease and the run
reference after the Lease is acquired and the reference is published, before the
PVC and seed work. Renewal is independent of the command queue, so an execute
longer than the Lease duration keeps both alive.

`LocalWorkspaceGuard` is the local workspace guard: a same-machine advisory
lock keyed by the resolved workspace path, held from `prepare` through `close`. It stops two local
processes from mutating one checkout. It is not the cross-machine authority.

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
workspace policy, resource names, the active Job, export state, and
abandonment. It records no credential, token, kubeconfig body, command text, or
step environment value. The ledger is recovery state, not a lock.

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
require a successful export or a recorded abandonment before deleting it,
delete resources in cleanup order, and remove the old ledger last. A run with a
preserved PVC and no export or abandonment blocks reset loudly. Old scope
ledgers are not migrated automatically.
