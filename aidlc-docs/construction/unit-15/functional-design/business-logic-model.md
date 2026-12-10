# Unit-15 Business Logic Model - Kubernetes/AKS External Backend Plugin

**Status**: APPROVED (2026-12-07T18:58:34Z). User: "approved".

**Scope**: End-to-end behaviour for one run or fanout entry. The model covers
run start, prepare and import, one Job execution, export, close, cancellation,
orphan recovery, fanout, egress, and release evidence. Every Mermaid diagram is
followed by a text alternative.

## Lifecycle Overview

Fabriek owns the call order. For one run, the public sequence is:

1. Load the explicit `extensions:` ref and register the provider.
2. `open(BackendOpenRequest)`.
3. `prepare(PrepareRequest)`.
4. `provision(command, env)` when setup work exists.
5. `execute(ExecutionRequest)` once per prepared operation.
6. `export(ExportRequest)` before a marked host-side workspace action, currently
   `commit`, through the plan-091 `before_host_action` hook.
7. `export(ExportRequest)` again at run end.
8. `cancel(reason)` when the operator interrupts an in-flight execution.
9. `close()`.

The final export runs in the run finalization path before `close` on normal,
failed, and cancelled paths while the local process survives. A hard local kill
leaves recovery to the labelled orphan path.

Export is not called after every step. The pre-host-action call and the run-end
call are the only export occasions in this release. The final commit, push, and
pull-request workflow remains host-side Fabriek behavior; the plugin only makes
the workspace available to it through export.

## Run Start and Open Flow

`KubernetesBackendProvider` is a factory, not a service. It validates
configuration and compatibility, resolves credentials, decodes the core-supplied
workspace policy, and returns one session. It creates no cluster resources.

```mermaid
flowchart TD
    A[Pipeline lists explicit module Class extension] --> B[Load extension and call register]
    B --> C{Plugin and Fabriek versions compatible}
    C -- No --> C1[BackendVersionError at load]
    C -- Yes --> D[add_backend registers the provider]
    D --> E[Compose selects kubernetes for run or fanout]
    E --> F[Provider.open with BackendOpenRequest]
    F --> G[Validate settings and credentials]
    G --> H{Settings and credentials valid}
    H -- No --> H1[BackendConfigurationError or BackendAuthenticationError]
    H -- Yes --> I[Decode workspace policy and build ResourceIdentity]
    I --> J[Read recovery ledger without mutating resources]
    J --> K[Session opened with mandatory ordered log stream]
```

Text alternative:

1. Fabriek reads the pipeline `extensions:` list. The operator names
   `fabriek_kubernetes.extension:KubernetesExtension` explicitly.
2. The loader imports the module and instantiates the extension. The extension
   calls `provider.check_version()` and then `registry.add_backend(provider)`.
3. The provider name is `kubernetes`. The declared public API major is `1`. The
   plugin declares its supported Fabriek range.
4. A version mismatch fails at load with `BackendVersionError` naming the
   plugin and both versions. Registration is atomic and leaves no partial
   provider.
5. Composition selects one backend for the run or the whole fanout. The plugin
   never selects a provider for a child.
6. `open` validates `PluginConfig` into immutable `KubernetesSettings`. Unknown
   keys, duplicate kubeconfig sources, unpinned images, and invalid names fail
   with `BackendConfigurationError`.
7. `open` resolves exactly one kubeconfig source into `ClusterCredentials` and
   builds the `ClusterGateway`. A missing, unreadable, invalid, or unreachable
   kubeconfig fails with `BackendAuthenticationError` before any resource is
   created.
8. `open` decodes `metadata["workspace_policy"]`. A non-empty workspace with no
   policy or a malformed policy fails with `BackendConfigurationError`. Only the
   empty conformance workspace resolves to an empty policy.
9. `open` builds `ResourceIdentity` from the run ID (the checkpoint thread ID
   from `BackendOpenRequest.run_id`), the namespace, a fresh session identifier,
   and the entry identity. The workspace path and pipeline path are not lock
   keys; a resumed run reuses the run ID.
10. `open` reads the recovery ledger by run ID without creating, adopting, or
    deleting resources. Adoption and reaping happen under the run Lease in
    `prepare`.
11. The session exposes its ordered log stream immediately. Fabriek checks the
    stream before prepare or execute; a session without it fails loudly.

## Prepare and Workspace Import Flow

`prepare` is idempotent and is the only place that creates or adopts the run
workspace. For a fresh workspace it seeds from the core-supplied filtered
policy; on the adoption path it attaches to the recorded active Job and does not
seed over the adopted claim. It never uses a second plugin-owned exclusion list.

```mermaid
flowchart TD
    P0[prepare] --> P1{Already prepared in this session}
    P1 -- Yes --> P2[Return the same PreparedWorkspace]
    P1 -- No --> P3[Acquire run Lease and refresh ledger]
    P3 --> P4{Prior ledger state for the run}
    P4 -- Active Job for the same work --> P5[Attach to the existing Job and do not create a second]
    P4 -- Preserved PVC without an active Job --> P5a[Fail loudly, preserve the PVC, direct the operator to export or abandon]
    P4 -- Export completed or abandoned, cleanup pending --> P4b[Reap full identity resources within the orphan bound]
    P4 -- No prior resources --> P6[Plan the filtered archive]
    P4b --> P6
    P6 --> P7[Exclude .git, gitignored paths, caches, state dir, sync-excludes]
    P7 --> P8{Exact commit archive eligible}
    P8 -- Yes --> P9[Use public GitHub HTTPS exact commit archive]
    P8 -- No --> P10[Use local filtered archive]
    P9 --> P11[Estimate uncompressed size]
    P10 --> P11
    P11 --> P12[Ensure PVC size and storage class]
    P12 --> P13[Apply the per-run NetworkPolicy]
    P13 --> P14[Ensure the selected egress proxy]
    P14 --> P15[Seed the PVC through a transfer pod]
    P15 --> P16{Seed succeeded}
    P16 -- No --> P17[Delete transfer pod and PVC copy, raise error]
    P16 -- Yes --> P18[Record ledger and return prepared workspace]
    P5 --> P18
    P5a --> P19[BackendExecutionError, no seed and no execution]
```

Text alternative:

1. A repeated `prepare` on the same session returns the same
   `PreparedWorkspace` with the local workspace as its root, without creating a
   second PVC or seeding twice.
2. The session acquires the run Lease and the local workspace guard. A live
   process holding the same run ID fails loudly rather than sharing it. The
   Lease is a `coordination.k8s.io/v1` Lease in the operator namespace. A
   holder that stops renewing is not cleared or deleted by the API;
   `LeaseGuard` detects expiry from `renewTime` plus `leaseDurationSeconds`
   and takes over with a `resourceVersion` compare-and-swap. The local
   workspace guard is a same-machine advisory lock keyed by the workspace path;
   it prevents two local processes from mutating one checkout.
3. If the ledger records an active Job for the same run, step, and job role,
   the session attaches to that Job using the ledger's recorded run and session
   identity, keeps its PVC and policy, and does not create a second Job or
   relabel adopted resources. Any other mismatch fails loudly and preserves.
   This is the only re-adoption path that continues execution.
4. If the ledger records a preserved PVC without an active Job, the session
   refuses new execution with a loud error. It preserves the claim and every
   labelled resource, and directs the operator to `workspace export` or
   `workspace abandon`. It never seeds over preserved changes and never starts
   new work on that claim. The engine's final export for this session reports
   no prepared workspace because this session never prepared one; the preserved
   claim remains for the operator path.
5. If the ledger records a completed export or explicit abandonment but the
   labelled resources still exist, the session reaps them with the full identity
   selector within the orphan bound, then proceeds with a fresh archive. A
   reaping failure fails loudly and preserves the resource set.
6. Otherwise the session plans the filtered archive:
   - Use the policy's `exclude_paths` and `cache_paths` directly: `.git`,
     gitignored paths, declared caches, the state-dir prefix, and sync-excludes
     are resolved by core H11/H12.
   - Never run `git check-ignore` in the plugin.
   - Use the optional exact-commit archive only when `commit_archive` is true,
     the worktree is clean, HEAD is a full commit, the remote is a public GitHub
     HTTPS remote, and the exact commit is reachable. Private, SSH, and unknown
     remotes always use the local filtered archive.
7. The session estimates the uncompressed filtered bytes and adds the documented
   build headroom. An explicit `workspace_size` smaller than the estimate fails
   loudly and names both values.
8. The session creates one `ReadWriteOnce` PVC with `volumeMode: Filesystem`. A
   claim that must grow requires a storage class that supports expansion;
   otherwise the session fails loudly.
9. The session applies one per-run NetworkPolicy. Ingress is deny-all. Egress
   denies by default, allows DNS to the cluster DNS pods, and allows only the
   selected profile's proxy and port.
10. Under the profile Lease, the session publishes the run reference and
    ensures one trusted egress proxy Deployment, Service, and ConfigMap for the
    selected profile. Proxy resources are profile-scoped and are not owned by
    the run; prune checks live references, held run Leases, and active Jobs.
11. The session creates one transfer pod with `role=transfer`, the restricted
    security context, and no service-account token. It streams the tar archive to
    `tar -x` inside the pod.
12. Archive members that are absolute, contain `..`, or resolve outside the
    workspace are rejected. A half-extracted seed is deleted and never used.
13. The transfer pod is deleted in a cleanup path even when the transfer fails.
14. On success, the session records the prepared state, PVC name, policy, and
    resource names in the ledger and returns the prepared workspace. If no Job
    has started, a failed prepare may delete the PVC because it is only a copy of
    the local workspace.

## Provision Flow

The provision mount policy is explicit: every non-empty setup Job mounts the
run PVC at the workspace root read-write. This is the sole exception to
strict-by-default step mounts because the public `provision(command, env)`
contract has no mount declaration.

`provision` is optional setup work. It creates one labelled setup Job with
`role=provision` on the run PVC and waits within the configured bound.

1. An empty command is a no-op.
2. The session renders the setup Job with `backoffLimit: 0`,
   `restartPolicy: Never`, the restricted security context, and the run egress
   policy.
3. The log pump starts before the terminal wait. The wait is bounded by
   `Timeouts.provision_seconds`.
4. A successful setup Job returns `None`.
5. A failed setup Job raises `BackendExecutionError` naming the Job and pod.
   It does not create a step verdict and does not consume a step attempt.
6. Every non-empty setup Job marks the workspace as possibly unique and resets
   the successful-export flag. An empty command is a no-op and creates no Job.

## Execute One Job Flow

One prepared `execute` maps to one Job. A command or action step produces one
Job. An agent step drives the sandbox terminal, so it produces one Job per
terminal invocation. Each Job mounts only the workspace paths its step
declares; a no-declaration step mounts no claim path. All Jobs for the run use
the same claim sequentially.

```mermaid
flowchart TD
    E0[execute] --> E1{Prepared}
    E1 -- No --> E1a[BackendExecutionError]
    E1 -- Yes --> E1b{Adopted active Job for this step}
    E1b -- Yes --> E7[Start the log pump for the adopted pod]
    E1b -- No --> E2[Map cwd and mounts to PVC paths]
    E2 --> E3[Create the per-execution Secret]
    E3 --> E4[Render the Job with backoffLimit zero and deadline]
    E4 --> E5[Create the Job]
    E5 --> E6[Record Job started and reset the export flag]
    E6 --> E7[Start the log pump before the wait]
    E7 --> E8[Wait for a terminal state within the bound]
    E8 --> E9{Terminal state}
    E9 -- Succeeded --> E10[Exit zero and wrote workspace]
    E9 -- Failed --> E11[Nonzero exit or pod failure]
    E9 -- Deadline --> E12[timed_out result]
    E9 -- Cancelled --> E13[BackendCancelledError]
    E9 -- API or log failure --> E14[BackendExecutionError]
    E10 --> E15[Drain the log pump]
    E11 --> E15
    E12 --> E15
    E15 --> E16[Return BackendResult]
    E13 --> E17[Delete the active Job and preserve the PVC]
    E14 --> E17
```

Text alternative:

1. `execute` fails with `BackendExecutionError` if `prepare` has not succeeded.
2. If the ledger recorded an active Job for the same step and work, the session
   attaches to it using the adopted identity and the recorded execution index,
   and starts its log pump. It does not create a second Job. A requested step
   that does not match the adopted Job fails loudly and preserves the adopted
   resources rather than guessing.
3. Otherwise the session maps `ExecutionRequest.cwd` and every declared mount
   from the local prepared-workspace path to the corresponding path under the
   PVC mount. Paths outside the workspace are rejected.
4. The session writes `ExecutionRequest.env` to a per-execution Secret. The
   Secret is referenced with `envFrom`; values are never copied into the Job
   manifest, a label, or an annotation.
5. The session renders one Job with `backoffLimit: 0`, `restartPolicy: Never`,
   `completions: 1`, `parallelism: 1`, and `activeDeadlineSeconds` from the
   request timeout or the configured Job bound. The command is passed as
   container args.
6. The session creates the Job and records that a Job has started. The claim may
   now hold unique changes, and the successful-export flag is reset. The ledger
   is updated with the Job name, role, and reset flag before the terminal wait
   begins, so a crash cannot leave a stale successful-export record.
7. The session locates the Job pod and starts the pod log pump before the
   terminal wait. Startup output is not lost. On re-adoption it reads the pod's
   available log from the start where the log subresource supports it, then
   follows; it does not claim lines the cluster has already rotated away.
8. The session waits for a terminal condition within the configured bound. Pod
   scheduling and volume attach or detach are tolerated within that bound. A
   stuck attach fails loudly with the pod and claim named.
9. The terminal mapping is explicit:
   - Exit code 0 is success. `BackendResult` reports the exit code, combined
     output as stdout, empty stderr, duration, `timed_out=False`, and
     `wrote_workspace=True` when at least one read-write mount was present and
     `False` when there were none.
   - A nonzero exit or pod failure returns a failed `BackendResult`. The plugin
     does not raise for the command failure and does not retry. The
     `wrote_workspace` flag is still the mount-based fact, because a failed Job
     may have written before it failed.
   - A deadline returns `exit_code=None` and `timed_out=True`. It is not
     success.
   - Cancellation that wins raises `BackendCancelledError`, deletes the active
     Job, and preserves the PVC.
   - A Job API, pod watch, exec, or log failure raises
     `BackendExecutionError`.
10. The log pump drains remaining lines before the result is returned.
11. The session returns the immutable `BackendResult`. It does not decide the
    verdict, route, or retry. The Job remains labelled for close cleanup or
    preservation; it is not deleted on success.
12. A later retry by Fabriek is a new step attempt and therefore a new Job with
    a new execution label. The previous Job is never reused.

## Export Flow

Export runs before a marked host-side workspace action, currently `commit`, and
again at run end. It is idempotent and never consumes the PVC.

Fabriek's `LiveBackendSession.before_host_action()` checks `workspace_export`.
If the capability is absent it raises `BackendCapabilityError` before the action
runs. If present it calls `export(ExportRequest())`. A truthful
`ExportReport(exported=False)` proceeds; the action decides whether there is
work to do.

```mermaid
flowchart TD
    X0[export from pre-host-action hook or run end] --> X1{Prepared remote workspace exists}
    X1 -- No --> X2[ExportReport exported false]
    X1 -- Yes --> X3[Create the transfer pod]
    X3 --> X4[Stream the full workspace tar filtered by policy]
    X4 --> X5{Transfer complete}
    X5 -- No --> X6[Delete transfer pod, raise BackendExecutionError, preserve PVC]
    X5 -- Yes --> X7[Validate members and extract into the staging directory]
    X7 --> X8{Archive valid}
    X8 -- No --> X9[Clean staging, raise BackendExecutionError, preserve PVC]
    X8 -- Yes --> X10[Apply write paths with atomic per-file writes]
    X10 --> X11{Declared writable path changed}
    X11 -- No --> X12[ExportReport exported false and record completed]
    X11 -- Yes --> X13[ExportReport exported true and record completed]
    X12 --> X14[Delete the transfer pod]
    X13 --> X14
    X14 --> X15[Return the report]
```

Text alternative:

1. On the normal run path, if no remote workspace has been prepared, export
   returns `ExportReport(exported=False)`. There is nothing to export. The
   operator CLI `workspace export` is the only path that exports a preserved PVC
   without a normal prepare; it re-adopts the ledger entry first.
2. The session creates one transfer pod with `role=transfer` and the restricted
   security context. It mounts the run PVC and carries no service-account token.
3. The transfer pod runs `tar -c` over the full run workspace, filtered by the
   policy exclusions. `.git` is never part of the archive.
4. The archive is streamed back to the local process. The transfer pod is
   deleted in a cleanup path whether the transfer succeeds or fails.
5. The local mirror validates every archive member. Absolute paths, `..`
   components, and paths outside the workspace are rejected. The archive is
   extracted into a staging directory under the state directory before any
   workspace write.
6. The mirror applies only the policy's `write_paths`, never the policy's
   exclusions and never `.git`. It uses per-file temporary writes and atomic
   replacement. It never deletes an untracked local file outside the declared
   write policy.
7. If no declared writable path changed, the report is
   `ExportReport(exported=False)`. This is a completed export with no changes,
   not an error. The successful export is still recorded because the remote
   workspace was inspected after the last Job start.
8. If declared writable paths changed, the report is
   `ExportReport(exported=True)`. The successful export is recorded.
9. A transfer, validation, or write failure raises `BackendExecutionError`. The
   staging directory is cleaned, the PVC and the rest of the run resource set
   are preserved, and the successful-export record stays false. If a write
   failure happens after some atomic replacements, the export still reports
   failure and never reports success; the operator owns cleanup of the partial
   local tree.
10. Export never deletes, consumes, or unmounts the PVC. A later Job start
    resets the successful-export record. Export may be called again before
    `commit` or at run end; the same archive applied twice produces the same
    local result and a truthful report.

## Close and Preservation Flow

`close` is idempotent. It removes the run resource set only when deletion is
safe. Preservation is a successful safety outcome, not a cleanup failure.

```mermaid
flowchart TD
    C0[close] --> C1{Already closed}
    C1 -- Yes --> C2[No op]
    C1 -- No --> C3[Stop log pumps]
    C3 --> C3a{This session owns or adopted a workspace}
    C3a -- No --> C3b[No op, do not touch prior resources]
    C3a -- Yes --> C4{Any Job started}
    C4 -- No --> C5[Delete run resources and the PVC copy]
    C4 -- Yes --> C6{Successful export after the last change}
    C6 -- Yes --> C5
    C6 -- No --> C7{Explicit abandonment recorded}
    C7 -- Yes --> C5
    C7 -- No --> C8[Preserve PVC, Jobs, pods, Secrets, transfer pods, NetworkPolicy]
    C8 --> C9[Record preservation in the ledger and report it]
    C5 --> C10[Aggregate cleanup failures]
    C9 --> C11[Closed]
    C10 --> C11
```

Text alternative:

1. A repeated `close` is a no-op.
2. The session stops every log pump. Existing retained events remain readable
   through the stream.
3. If this session never prepared a workspace, or if its `prepare` refused a
   preserved PVC, it owns no run resource set. `close` is a no-op and never
   deletes prior attempt resources. For an adopted claim, the ledger supplies
   `job_started`, `export_completed`, and `abandoned`; the current process does
   not treat the claim as a fresh copy.
4. The session evaluates `PreservationDecision`:
   - No Job has started: the claim is only a copy of the local workspace, so
     all run resources may be deleted.
   - A successful export followed the last Job start: the declared writable
     changes are local, so deletion is allowed.
   - Explicit abandonment is recorded: deletion is allowed without an export.
   - Otherwise the workspace may hold unique changes, so deletion is not
     allowed.
5. When deletion is allowed, the close order is:
   1. Active Job and pod.
   2. Per-execution Secrets.
   3. Transfer pods.
   4. Run NetworkPolicy.
   5. PVC.
   Every deletion uses the full run, session, and role selector. For an
   adopted set, the selector is the ledger identity; for resources created by
   this session, it is the current identity. The two full selectors are never
   combined into a label-only selector.
6. When deletion is not allowed, the session preserves the entire run resource
   set: PVC, Jobs, pods, per-execution Secrets, transfer pods, and the run
   NetworkPolicy. It records the preservation, PVC name, workspace policy, and
   the operator commands that can export or abandon the workspace.
7. Preservation is reported on the log stream as a safety outcome. It is not a
   `BackendCleanupError` and does not overwrite the run outcome.
8. Cleanup failures are aggregated into one `BackendCleanupError` naming each
   resource and reason. The original run failure or success is not overwritten.
9. Proxy resources are excluded from the close plan because they are
   profile-scoped and may be shared by other runs.
10. The session marks its run reference draining, releases the local workspace
    guard, and releases the run Lease after recording cleanup or preservation,
    including when cleanup fails. A preserved resource set remains discoverable
    through the ledger, and a later operator export or abandonment reacquires
    the Lease.

## Cancellation Flow

`cancel` deletes the active Job with a bounded foreground delete and leaves the
workspace intact. The engine records the cancelled run.

```mermaid
flowchart TD
    K0[cancel reason] --> K1{Active Job exists}
    K1 -- Yes --> K2[Bounded foreground delete of Job and pod]
    K1 -- No --> K3[Record no active Job]
    K2 --> K4[Record cancellation, in-flight execute raises BackendCancelledError]
    K3 --> K4
    K4 --> K5[Preserve the workspace and its labels]
    K5 --> K6{Local process survives}
    K6 -- Yes --> K7[Run finalization exports then closes]
    K6 -- No --> K8[Later attempt uses the orphan path]
    K7 --> K9[Close deletes only after a successful export or abandonment]
```

Text alternative:

1. `cancel(reason)` locates the active Job.
2. If a Job is active, the session performs a bounded foreground delete of the
   Job and its pod. The delete respects the cleanup bound. A deletion failure is
   reported as `BackendCleanupError`; the workspace is not deleted.
3. An in-flight `execute` raises `BackendCancelledError`. If the container
   reached exit code 0 at the same moment, cancellation still wins for the local
   run and the Job is not reported as successful.
4. The session leaves the PVC, labels, and ledger intact. It does not mark the
   workspace exported.
5. If the local process survives, Fabriek runs the final export and then
   `close`. A successful export permits cleanup; a failed or absent export
   preserves the run resource set.
6. If the local process is killed, the next attempt with the same run ID reads the
   ledger and uses the orphan path. The preserved PVC is never deleted merely
   because no process is currently attached.

## Orphan Recovery Flow

Recovery is bounded and label-scoped. It never creates a second Job for work that
is already active.

```mermaid
flowchart TD
    R0[New attempt with the same run ID] --> R1{Run Lease held by a live process}
    R1 -- Yes --> R2[Fail loudly and do not share the run ID]
    R1 -- No --> R3[Read the recovery ledger]
    R3 --> R4{Ledger entry for this run}
    R4 -- Yes --> R5[Adopt the recorded identity, PVC, policy, and active Job]
    R4 -- No --> R6[List full identity resources older than the grace period]
    R5 --> R7{Same work already active}
    R7 -- Yes --> R8[Attach to the Job and never create a second]
    R7 -- No --> R9{Export completed or abandoned}
    R9 -- Yes --> R10[Reap labelled resources within the bound]
    R9 -- No --> R11[Preserve until export or abandonment]
    R6 --> R6a[Reap resources that cannot hold workspace state]
    R6a --> R11
    R8 --> R12[Continue with adopted state]
```

Text alternative:

1. A new attempt uses the run ID from `BackendOpenRequest.run_id` (the
   checkpoint thread ID). A resumed run reuses the same run ID; a fresh run gets
   a new thread ID.
2. If a live process holds the run Lease, the new attempt fails loudly. The
   Kubernetes Lease is the cross-machine authority. A same-machine local
   workspace guard keyed by the workspace path prevents two local processes from
   mutating one checkout; it is not the cross-machine authority. The new attempt
   does not delete the other process's resources.
3. The attempt reads the plugin-local ledger by run ID. If an entry exists, it adopts the
   recorded resource identity, PVC, workspace policy, resource names, and active
   Job. Adopted resources keep the ledger's run and session labels; the new
   attempt never relabels them.
4. If an active Job is recorded for the same work, the attempt attaches to it
   using the ledger identity and does not create a second Job. Completed Jobs
   are collected from the ledger.
5. If no active Job exists, the attempt checks whether the ledger records a
   successful export or explicit abandonment.
6. With a successful export or abandonment, the attempt may reap the adopted
   labelled resources within the bounded orphan timeout, using the ledger
   identity. The PVC is deleted only through the same preservation decision used
   by `close`.
7. Without a successful export or abandonment, the attempt preserves the PVC
   and the run resource set. It records the preservation and exposes the
   operator export and abandon commands.
8. Without a ledger, the reaper lists only resources matching the full run,
   run, session, and management labels, older than the orphan grace period. It
   may reap resources that cannot hold workspace state, but it preserves the PVC
   and any resource whose export state is unknown. It never deletes a PVC that
   may hold unexported changes.
9. Ambiguous state, such as conflicting ledger entries or an unreadable PVC
   owner, fails loudly and preserves resources rather than guessing.
10. Every orphan operation is bounded. A stuck remote resource does not hang
    the local operator.

## Fanout Flow

One backend serves the whole fanout invocation. Each entry opens an independent
session and has its own run, PVC, Jobs, logs, retry accounting, and cleanup. The
local parent and local view model remain authoritative.

```mermaid
flowchart TD
    F0[Local fanout invocation] --> F1[Resolve one backend for the invocation]
    F1 --> F2[Local parent creates or reuses entry worktrees and child processes]
    F2 --> F3[Child entry A]
    F2 --> F4[Child entry B]
    F3 --> F5[Session A with own run, PVC, Jobs, logs, cleanup]
    F4 --> F6[Session B with own run, PVC, Jobs, logs, cleanup]
    F5 --> F7{Entry A result}
    F6 --> F8{Entry B result}
    F7 -- Failure --> F9[Sibling continues unless the operator cancels]
    F8 -- Failure --> F9
    F7 -- Success --> F10[Local fanout aggregate]
    F8 -- Success --> F10
    F9 --> F10
    F10 --> F11[Local fanout page authoritative]
    F1 -. operator cancel .-> F12[Cancel every active entry]
```

Text alternative:

1. The local fanout parent resolves one backend selection for the whole
   invocation and passes the same selection to every child. Mixed-backend
   fanout is out of scope.
2. The parent creates or reuses one worktree and one child process per entry.
3. Each child opens exactly one session. Each entry has its own run id, session
   id, PVC, labelled Jobs, log stream, retry accounting, and cleanup set.
4. One child failure does not stop sibling entries. The parent aggregates the
   per-entry facts and continues the siblings unless the operator cancels the
   fanout.
5. An operator cancel requests cancellation for every active child. Each child
   deletes its active Job and preserves its workspace under the normal
   cancellation and close rules.
6. The local fanout aggregate and landing page remain the view. There is no
   cluster fanout parent, cluster run store, or cluster-served page.
7. Because entry run IDs differ, cleanup for one entry can never match another
   entry's resources.

## Egress Apply Flow

1. The operator defines named profiles in `backend_config.egress_profiles`.
2. The catalog validates each profile. Raw CIDRs, wildcards, loopback,
   link-local, cluster-internal names, the cloud metadata address, NAT64, 6to4,
   and Teredo are rejected.
3. Pipeline input selects a profile name only. It never supplies a target list
   or CIDR.
4. `prepare` ensures one proxy Deployment, Service, and ConfigMap for the
   selected profile, keyed by the profile digest.
5. `prepare` applies one per-run NetworkPolicy before the first Job. Ingress is
   deny-all. Egress allows DNS and the selected proxy only.
6. A step whose egress facts do not match the selected run profile fails with
   `BackendConfigurationError`. The plugin never widens or narrows the run
   silently.
7. A cluster without NetworkPolicy enforcement is not a supported deployment.
   `doctor` reports the CNI and policy capability.

## Release Evidence Flow

```mermaid
flowchart LR
    A[Fake-client unit tests] --> G[Release gate]
    B[Hypothesis property tests] --> G
    C[Public conformance seam] --> G
    D[Kind integration] --> G
    E[AKS smoke with a real LLM step] --> G
    F[Two-child private repository fanout] --> G
    G --> H[Release evidence record]
```

Text alternative:

1. Fake-client unit tests cover settings, identity and labels, archive filters,
   manifests, Job state mapping, log ordering, export mirror behaviour, cleanup
   selection, and the error taxonomy.
2. Hypothesis property tests cover pure mappings, profile parsing, label and
   resource identity invariants, archive metadata round trips, export round
   trips where applicable, and workspace size calculations.
3. The public conformance seam runs against the provider, including the
   empty-workspace case and the missing-credential hook.
4. Kind integration uses a real API server and covers Jobs, PVCs,
   NetworkPolicies, transfer, cancellation, and orphan recovery.
5. A real AKS smoke test runs a real LLM step with the operator kubeconfig, a
   digest-pinned image, a selected egress profile, and a verified workspace
   export.
6. A two-child private-repository fanout proves independent sessions, sibling
   isolation, and the local landing page.
7. All evidence is recorded before release. A failure is a release blocker, not
   an optional example.

## Failure and Error Branches

| Flow | Failure | Plugin result | Resource state |
|---|---|---|---|
| Open | Unknown or invalid config key | `BackendConfigurationError` | No cluster resource created |
| Open | Missing, invalid, or unreachable kubeconfig | `BackendAuthenticationError` | No cluster resource created |
| Open | Incompatible Fabriek or plugin API version | `BackendVersionError` | No session or partial registration |
| Open | Missing or malformed workspace policy for a non-empty workspace | `BackendConfigurationError` | No PVC or Job |
| Prepare | PVC too small or storage class cannot expand | `BackendConfigurationError` | Claim deleted if no Job started; local workspace untouched |
| Prepare | NetworkPolicy or proxy cannot be applied | `BackendConfigurationError` or `BackendExecutionError` | Pre-Job run resources deleted where safe; local workspace untouched |
| Prepare | Seed transfer fails or archive is invalid | `BackendExecutionError` | Transfer pod and half seed deleted; PVC copy deleted if no Job started |
| Prepare | Preserved PVC with no active Job for the run | `BackendExecutionError` naming export and abandon | Preserved claim and labelled resources untouched; final export reports no prepared workspace |
| Provision | Setup Job fails or deadline expires | `BackendExecutionError` | Job and Secret remain labelled; preservation applies at close |
| Execute | Command exits nonzero | `BackendResult` with the nonzero exit code | PVC preserved; engine decides retry or fail |
| Execute | Job deadline | `BackendResult(exit_code=None, timed_out=True)` | PVC preserved; engine fails the step |
| Execute | Job API, pod watch, exec, or log failure | `BackendExecutionError` | Active Job and PVC preserved for diagnosis or close |
| Execute | Cancellation wins | `BackendCancelledError` | Active Job deleted; PVC preserved |
| Export | Transfer, validation, or local write failure | `BackendExecutionError` | PVC and run resource set preserved; no success reported |
| Export | No declared writable path changed | `ExportReport(exported=False)` | Export completion recorded; not an error |
| Close | Deletion allowed and one deletion fails | `BackendCleanupError` with every failure named | Remaining resources reported; original run outcome kept |
| Close | Workspace may hold unique changes | Preservation outcome, no exception | Entire run resource set preserved and recorded |
| Cancel | Active Job deletion fails | `BackendCleanupError` | Workspace preserved; local run remains cancelled |
| Orphan | Conflicting or unreadable state | Loud error | Resources preserved rather than guessed |
| Orphan | Export completed or abandonment recorded | Bounded reap | Full identity resources deleted; PVC gate still applies |

No branch converts a failed, timed-out, cancelled, or unexported workspace into
a successful result.

## Preservation Matrix

| Condition | Delete PVC | Delete other run resources | Report |
|---|---|---|---|
| No Job started | Yes | Yes | Cleanup complete |
| Successful export after the last Job start | Yes | Yes | Cleanup complete |
| Explicit abandonment recorded | Yes | Yes | Abandoned and cleaned |
| Job started, no successful export, no abandonment | No | No | Preserved; operator export or abandon |
| Export failed | No | No | Preserved; loud export failure |
| Export never called | No | No | Preserved |
| `workspace_export` absent or never completed | No | No | Preserved |
| Cancel then successful final export | Yes | Yes | Cleanup complete |
| Cancel then failed or absent export | No | No | Preserved |

The matrix applies to the whole run resource set, not only the PVC.

## Lifecycle Events

The session emits ordered `LogEvent` values for these lifecycle points. Events
carry resource names and reasons, never credential or environment values.

1. `prepare_started`
2. `workspace_policy_decoded`
3. `pvc_ready`
4. `seed_source_selected`
5. `seed_complete`
6. `proxy_ready`
7. `network_policy_applied`
8. `job_created`
9. `job_terminal`
10. `export_started`
11. `export_complete`
12. `cleanup_started`
13. `cleanup_complete`
14. `preserved`
15. `abandoned`

Readable lines are mirrored to the existing console capture. The plugin never
starts a second UI.

## Bounded Operations

| Operation | Bound source | On expiry |
|---|---|---|
| Job wait | Request timeout or `Timeouts.job_seconds` | `BackendResult(timed_out=True)` or loud timeout |
| Provision | `Timeouts.provision_seconds` | `BackendExecutionError` |
| Seed transfer | `Timeouts.transfer_seconds` | `BackendExecutionError`; half seed deleted |
| Export transfer | `Timeouts.transfer_seconds` | `BackendExecutionError`; PVC preserved |
| Log idle | `Timeouts.log_idle_seconds` | Loud log-stream failure |
| Cancellation | `Timeouts.cleanup_seconds` | `BackendCleanupError`; workspace preserved |
| Close cleanup | `Timeouts.cleanup_seconds` | `BackendCleanupError` with each failure named |
| Orphan recovery | `Timeouts.orphan_seconds` | Loud error; resources preserved |
| `doctor` checks | Per-check bounds | Fail line naming the check |

## Concurrency and Ordering Rules

1. `execute` calls are serialized. At most one Job is active per session.
2. `export` runs only when no Job is active. Fabriek calls it before a marked
   host action or at run end, not while a step is in flight. A concurrent export
   fails loudly rather than reading a moving workspace.
3. `close` waits for the in-flight result path or the log pump within the
   cleanup bound before it plans deletion.
4. `cancel` may run while `execute` is in flight. The cancellation wins for the
   local run; the active Job is deleted and the in-flight execute raises
   `BackendCancelledError`.
5. A Job start always resets the successful-export record, regardless of
   whether the Job later succeeds, fails, times out, or is cancelled.
6. Fanout entries never share a session, claim, gateway, log stream, or cleanup
   set.

## Interpretation Notes

1. **One Job per step.** This design uses the application-design interpretation
   from D7: one Job per prepared `execute` call. A command or action step is one
   Job; an agent step is one Job per terminal invocation, all on the same PVC.
   The phrase "one Job per step" in the requirements is read this way and does
   not mean one Job per configured step.
2. **Provision writes count as workspace changes.** Every non-empty `provision`
   setup Job mounts the run PVC at the workspace root read-write and marks the
   workspace as possibly unique, resetting the successful-export flag. This is
   the sole exception to strict-by-default step mounts. The component design's
   "step Job" phrasing is read this way to satisfy "changed workspace" in
   FR-15.12 and FR-15.32. It prevents a failed provision from discarding writes
   that a later export has not seen.
3. **No-change export records completion.** `ExportReport(exported=False)` means
   no declared writable path changed. The export itself completed after the last
   Job start, so the session records successful completion. This is not an
   error, and it is distinct from a failed export, which raises and records
   nothing.
4. **Cross-process re-adoption uses two identities.** A later process has fresh
   run and session ids. When it adopts an active Job, it uses the ledger's
   recorded identity for that adopted resource set and its own identity for any
   new resources. Cleanup tracks both full identity sets and never matches by a
   shared label alone. A new process never relabels adopted resources.
5. **Partial local writes.** The mirror validates the whole archive into staging
   before applying any file. Per-file writes are atomic. If a later write fails,
   the export raises and never reports success; already-replaced files remain
   for the operator to clean up. The PVC is preserved.
6. **Workspace policy prerequisite.** The plugin requires the core-side
   `metadata["workspace_policy"]` handoff described in D9. The installed core
   open path and the plugin must agree on this handoff before the plugin
   release. If the installed Fabriek does not supply it, the plugin refuses to
   run and names the supported range; it does not fall back to copying caches or
   the state directory.
7. **Export occasions.** Export is called before a marked workspace-reading host
   action, currently `commit`, through the plan-091 hook, and at run end. It is
   not called after every step. The run-end call happens before `close` on
   normal, failed, and cancelled paths while the process survives.

8. **Shared gitignore helper.** H12 moves `CommandRunner` and
   `resolve_ignored_paths` into core so the workspace policy supplier and
   Docker use one `git check-ignore` implementation. The plugin decodes the
   resulting policy and never runs its own ignore resolver.
9. **Empty conformance workspace.** `run_conformance` passes an empty
   temporary workspace without a workspace policy. That exact empty workspace
   resolves to an empty policy. A non-empty workspace without a policy is a
   `BackendConfigurationError`.

## Files and Reuse Points

The Keep it DRY analysis is `aidlc-docs/construction/unit-15/reuse-analysis.md`.
It records every component and the blocking reuse decision.

### Reused unchanged

- Public contract and value types: `src/fabriek/plugin/contract.py`; plugin
  modules import only `fabriek.plugin`.
- Registration: `src/fabriek/core/backend/registry.py`
  `BackendRegistry.add_backend`; extension loading and audit in
  `src/fabriek/engine/registry.py` and `src/fabriek/engine/plugin_audit.py`.
- Engine composition and selection: `src/fabriek/engine/compose.py`; CLI
  `--backend`; `backend list` and `inspect`.
- Conformance: `src/fabriek/plugin/conformance.py` `run_conformance`.
- Run model and step executor: `src/fabriek/core/run/` and
  `src/fabriek/core/orchestration/step_executor.py`.
- Fanout aggregate, local parent, and progress: `src/fabriek/core/fanout/`,
  `src/fabriek/engine/repo_fanout.py`, and
  `src/fabriek/engine/fanout_progress.py`.
- View model and viz: `src/fabriek/core/view/read_model.py` and
  `src/fabriek/viz/`.
- Pre-host-action and final export: `src/fabriek/engine/registry.py`,
  `src/fabriek/engine/stages.py`, `src/fabriek/engine/compose.py`, and
  `src/fabriek/engine/graph.py`.
- Docker default backend: `src/fabriek/backends/docker/`; the plugin does not
  modify it.

### Extended or generalized in core

- H11 workspace policy supplier: extend the `BackendOpenRequest` construction
  in `src/fabriek/engine/graph.py` with `metadata["workspace_policy"]`, built
  from `PipelineConfig.caches`, `PipelineConfig.sync_excludes`,
  `MountSet.rw_paths`, and the shared gitignore helper.
- H12 shared gitignore helper: move `CommandRunner` and
  `resolve_ignored_paths` from `src/fabriek/backends/docker/backend.py` into
  `src/fabriek/core/` and keep the Docker call sites on the same helper. No
  second `git check-ignore` implementation.
- S9 core import guard: extend `tests/test_core_import_direction.py` to reject
  a `kubernetes` import in core.
- E7 QA command: add the kind phase to the private plugin repository's copy of
  `.opencode/commands/qa-regression.md`; the core command remains Docker and
  core only.

### New in the private plugin distribution

The provider, session, Kubernetes settings and credentials, PVC workspace, Job
runner, log streamer, egress profile/proxy/NetworkPolicy, recovery
ledger/reaper, cleanup coordinator, operator CLI, manifests, fake/kind/AKS/
fanout harnesses, package, and docs are new code in `fabriek-kubernetes`. They
are listed as P1-P23 and E1-E6/E8 in the reuse analysis. No unit-6 PoC code is
copied.

### Boundary

The plugin imports only `fabriek.plugin` and adds no second registry,
orchestration path, retry/verdict model, fanout model, view model, exclusion
list, or run store. Core adds no Kubernetes import, dependency, manifest, or
command branch.

## Requirement Traceability

This table maps each flow to the requirements it realizes. The complete 61-ID
mapping is in `domain-entities.md` and `business-rules.md`.

| Flow | Requirements |
|---|---|
| Run start and open | FR-15.5, FR-15.6, FR-15.23, FR-15.24, FR-15.25, NFR-15.1, NFR-15.3, NFR-15.13 |
| Prepare and import | FR-15.12, FR-15.15, FR-15.16, FR-15.17, FR-15.18, FR-15.27, NFR-15.5, NFR-15.6, NFR-15.7, NFR-15.8 |
| Provision | FR-15.6, FR-15.9, NFR-15.9, NFR-15.10 |
| Execute one Job | FR-15.11, FR-15.13, FR-15.14, FR-15.37, FR-15.38, NFR-15.9, NFR-15.10, NFR-15.11 |
| Export | FR-15.12, FR-15.20, FR-15.22, FR-15.32, NFR-15.7, NFR-15.9 |
| Close and preservation | FR-15.12, FR-15.32, FR-15.33, NFR-15.9, NFR-15.10 |
| Cancellation | FR-15.14, FR-15.30, NFR-15.9, NFR-15.10 |
| Orphan recovery | FR-15.32, FR-15.33, NFR-15.10 |
| Fanout | FR-15.10, FR-15.34, FR-15.35, FR-15.36 |
| Egress apply | FR-15.27, FR-15.28, NFR-15.6 |
| Release evidence | FR-15.40, FR-15.41, FR-15.42, NFR-15.12, NFR-15.14, NFR-15.16 |
