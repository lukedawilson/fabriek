# Unit-15 Business Rules - Kubernetes/AKS External Backend Plugin

**Status**: APPROVED (2026-12-07T18:58:34Z). User: "approved".

**Scope**: Numbered behavioural rules for the private `fabriek-kubernetes`
distribution. Each rule cites the functional or non-functional requirement it
enforces. The traceability table at the end maps every FR-15.x and NFR-15.x to
at least one rule.

## Rule Format and Precedence

Rules use a `BR` prefix, an uppercase area code, and a two-digit sequence.
Where rules interact, the following precedence applies:

1. Safety and preservation outrank cleanup. A resource that may hold the only
   workspace copy is never deleted to satisfy a cleanup deadline.
2. Cancellation outranks a late success result. A Job that finished while
   cancellation was being applied is still cancelled on the local run.
3. Fabriek's engine retry policy outranks any Kubernetes retry behaviour.
   Kubernetes Job retries are always zero.
4. Version, configuration, and credential validation outrank resource
   creation. An invalid open creates no cluster resources.
5. The core-supplied workspace policy outranks any plugin default. The plugin
   never invents a second exclusion list.
6. Cleanup failure never overwrites the original run outcome. Preservation is
   reported as a safety outcome, not as a cleanup failure.
7. A failed, timed-out, or cancelled execution is never converted into a
   successful result.

## Session Lifecycle (BR-SESS)

- **BR-SESS-01** One provider opens exactly one session per run or fanout
  entry. A session is never shared, reused, or cached across runs or entries.
  (FR-15.6, FR-15.30, FR-15.34)
- **BR-SESS-02** `open` validates `PluginConfig`, resolves and validates
  credentials, checks the declared Fabriek and plugin API versions, and decodes
  the core-supplied workspace policy. It creates no cluster resources.
  (FR-15.5, FR-15.23, FR-15.24, FR-15.25)
- **BR-SESS-03** The session owns the Kubernetes client boundary, namespace,
  one per-run PVC, the active Job, the log stream, export and abandonment state,
  and the labelled cleanup set. It is not persisted and owns no run store,
  pipeline graph, verdict, retry count, or view model.
  (FR-15.9, FR-15.10)
- **BR-SESS-04** `prepare` is idempotent for the same session, but only after
  it acquires the local guard and the run Lease and passes the live fence. A
  repeated call returns the prepared workspace only when the observed Lease
  epoch matches the epoch at which the claim was prepared and the prepared PVC
  marker is present; it never seeds twice or starts a second heartbeat. A
  prepare after a Lease loss reacquires with a new holder and epoch, re-ensures
  the profile and NetworkPolicy, and never re-seeds an existing PVC.
  (FR-15.12, NFR-15.8)
- **BR-SESS-05** `provision` and `execute` fail loudly with
  `BackendExecutionError` when called before a successful `prepare`. On the
  normal run path, `export` before `prepare` returns
  `ExportReport(exported=False)` because there is no prepared remote workspace.
  The operator CLI export path is the only export that may run without a normal
  prepare; it explicitly re-adopts a preserved PVC first. (FR-15.6, NFR-15.9)
- **BR-SESS-06** Session `status` is informational. The public values are
  `prepared`, `provisioned`, `executing`, `exported`, and `closed`. Fabriek
  never gates scheduling or retry decisions on the status value. (FR-15.9)
- **BR-SESS-07** `close` is idempotent. A repeated call is a no-op and does not
  delete additional resources or change a preservation record. A session that
  never prepared, or that refused a preserved PVC, owns no run resource set and
  never deletes prior attempt resources. (FR-15.6, FR-15.12)
- **BR-SESS-08** The session returns execution facts only. It never decides
  whether a step passed or failed, whether to retry, which stage runs next, or
  how a fanout entry is aggregated. (FR-15.9, FR-15.13)
- **BR-SESS-09** For a fresh workspace, `prepare` ensures the PVC, applies the
  per-run NetworkPolicy, ensures the selected egress proxy, and seeds the claim
  before the first Job. On the adoption path it re-applies the same run policy
  and proxy idempotently and does not seed over the adopted claim. A failure in
  any mandatory preparation step prevents execution.
  (FR-15.12, FR-15.27, NFR-15.9)
- **BR-SESS-10** Every resource created for a run carries the full identity
  labels: run, session, entry, and role, plus step and execution where
  applicable. (FR-15.31)
- **BR-SESS-11** At most one Job is active per session. `execute` calls are
  serialized in the order Fabriek issues them; an overlapping call fails
  loudly rather than creating a second active Job. (FR-15.11, FR-15.33)
- **BR-SESS-12** Fabriek calls `close` after the final export. The session
  records either a completed cleanup or a preservation outcome, and a later
  operator export or abandonment can finish the cleanup.
  (FR-15.6, FR-15.12)

## Workspace Import, Export, and Preservation (BR-WS)

- **BR-WS-01** Each run or fanout entry uses exactly one
  `ReadWriteOnce` PVC with `volumeMode: Filesystem` and the operator-selected
  storage class. (FR-15.15, NFR-15.8)
- **BR-WS-02** The seed archive excludes `.git`, gitignored paths, declared
  caches, the run state directory, and the sync-excludes carried in the
  policy's `exclude_paths`. (FR-15.16, NFR-15.7)
- **BR-WS-03** Gitignored paths are resolved by the shared core helper H12
  with `git check-ignore` and carried in the workspace policy; the plugin
  decodes the policy and never runs its own ignore resolution. (FR-15.16)
- **BR-WS-04** The exact-commit GitHub HTTPS archive is used only when
  `commit_archive` is enabled, the local worktree is clean, HEAD is a full
  commit, the remote is a public GitHub HTTPS remote, and the exact commit is
  reachable. Otherwise the local filtered archive is the source of truth.
  (FR-15.17)
- **BR-WS-05** Private, SSH, and unknown remotes always use the local filtered
  archive. The plugin never acquires or stores a GitHub credential.
  (FR-15.17, FR-15.23, NFR-15.3)
- **BR-WS-06** The seed is a deterministic tar archive streamed to the transfer
  pod. The plugin does not create a full second copy of the workspace on the
  operator disk. The transfer image is validated to contain `tar` before the
  first transfer; a missing tool fails loudly with the image named.
  (FR-15.16)
- **BR-WS-07** Archive members that are absolute, have a drive prefix, contain
  a `..` component or a NUL byte, or resolve outside the workspace are rejected.
  One canonicalizer strips repeated leading `./`, empty and interior `.`
  segments, repeated slashes, and a trailing slash, and is shared by the seed
  validator and the remote inventory parser. A half-extracted seed is deleted
  and never used. (FR-15.16, NFR-15.7)
- **BR-WS-08** The planned size is the filtered uncompressed estimate plus the
  documented build headroom, rounded up. An explicit `workspace_size` smaller
  than the estimate fails loudly and names both values.
  (FR-15.18, NFR-15.8)
- **BR-WS-09** A claim is grown only when the storage class supports expansion.
  A class that cannot expand fails loudly rather than silently providing a
  smaller workspace. (FR-15.18, NFR-15.8)
- **BR-WS-10** Export returns the full run workspace as one logical archive at
  run end and before a marked host-side action that reads the workspace,
  currently `commit`. Export is not called after every step.
  (FR-15.20, FR-15.22)
- **BR-WS-11** Export is idempotent. A repeated export with no workspace change
  returns `ExportReport(exported=False)` with `wrote=0` and `deleted=0` and is
  not an error.
  A mode-only change is a write. A target whose mode is unreadable (`0000` or
  `0111`) is rewritten on every export, a deliberate tested exception to
  idempotence, because its bytes cannot be compared without reading it.
  (FR-15.20)
- **BR-WS-12** Export applies only regular files under the policy's declared
  writable paths, never touches `.git`, and never deletes a local-only path.
  The archive is validated into a staging directory under the workspace root
  before any workspace write; every target is preflighted through directory
  descriptors with `O_NOFOLLOW`, and per-file writes are applied with an atomic
  same-filesystem rename. A leaf symlink is replaced by name without following
  it; a symlinked ancestor, directory, FIFO, socket, or device target fails the
  whole export before any write. Setuid, setgid, and sticky bits are stripped,
  and a partial local write is never reported as success. A seeded path absent
  from the validated remote inventory is reported only: this version performs
  no local deletion reconciliation, which plan 100 owns. (FR-15.20, NFR-15.7,
  NFR-15.9)
- **BR-WS-13** Export never consumes, deletes, or unmounts the PVC. The remote
  copy remains available for a later export or an explicit abandonment.
  (FR-15.12, FR-15.20)
- **BR-WS-14** Step Jobs mount the same PVC sequentially, so step changes
  persist without per-step copies or per-step git commits. No GitHub branch or
  pull request is used as the step-to-step transport.
  (FR-15.15, FR-15.21)
- **BR-WS-15** Before any Job has started on the claim, the PVC is only a copy
  of the local workspace and may be deleted after a failed prepare or a close
  with no changes. After the first Job starts, the PVC may hold unique changes
  and is preserved until a successful export or explicit abandonment.
  (FR-15.12, FR-15.32)
- **BR-WS-16** Every Job start resets the successful-export flag. An export
  before `commit` cannot authorize PVC deletion after a later step.
  (FR-15.12, FR-15.32)
- **BR-WS-17** Caches and object storage are not supported in the first
  release. The plugin does not create a cache volume and does not claim
  object-storage workspace support. (FR-15.19)
- **BR-WS-18** `.git` at any depth never enters the seed archive, is never
  present in an export archive, and is never written by the export mirror. The
  plugin staging prefix at the workspace root and the state directory are
  excluded the same way. The transfer container must reach Running within the
  readiness timeout, the exec stream is binary and requires the v5 subprotocol,
  and a zero-byte or structurally invalid archive is an error, never an empty
  success. (FR-15.16, FR-15.20, NFR-15.7)

- **BR-WS-19** Local export deletion is limited to a complete durable seed
  baseline, a validated remote inventory, and unchanged seeded files. A seeded
  regular file or symlink is deleted only when the baseline is complete and
  matches the claim, the path is absent from the validated remote inventory,
  it is canonical and inside a declared writable root, it has no `.git`
  component at any depth, it is outside the plugin state directory, and the
  local object matches the seeded size, digest, permission bits, or exact
  symlink target. A local edit, a mode-only change, a retargeted or swapped
  symlink, a new local file, a directory, a FIFO, a socket, and a device are
  preserved with a reason. Deletion never recurses and never follows a
  symlink; the final `stat`/`readlink` immediately precedes the `unlink`, and
  the pass fences before each 64-path chunk and once after the last delete.
  (FR-15.20, NFR-15.7, NFR-15.9)
- **BR-WS-20** A prepared PVC carries the durable marker
  `fabriek.io/prepared=<generation>`; a failed seed writes
  `fabriek.io/quarantine=<run>`. The ledger is saved with `prepared=False`
  before seeding and `prepared=True` only after the marker is written. A
  quarantine annotation wins over every prepared signal, and a quarantined PVC
  is preserved: only `workspace reset --run` deletes it, and retry, export, and
  abandon name that command. A legacy `prepared=None` entry is unknown and is
  never reset-eligible on the strength of `False`. (`prepare`, `reset`)

## Job Execution (BR-JOB)

- **BR-JOB-01** One Kubernetes Job executes one prepared `execute` call. A
  command or action step produces one Job. An agent step drives the sandbox
  terminal, so it produces one Job per terminal invocation, all on the same
  PVC. No Job spans two executions or owns traversal.
  (FR-15.11)
- **BR-JOB-02** Every Job sets `backoffLimit: 0`, `restartPolicy: Never`,
  `completions: 1`, and `parallelism: 1`. (FR-15.13)
- **BR-JOB-03** `activeDeadlineSeconds` comes from the request timeout when
  present, otherwise from the configured Job bound. It is never unbounded.
  (NFR-15.10)
- **BR-JOB-04** Step environment is written to a per-execution Secret and
  referenced with `envFrom`. The Secret is deleted with its Job. The command is
  passed as container args, never as a label or annotation.
  (FR-15.26, NFR-15.3)
- **BR-JOB-05** A Job mounts only the workspace paths its step declares.
  There is no implicit PVC root mount and no-declaration step mounts nothing.
  Declared read-only mounts are rendered as read-only `subPath` mounts so the
  step cannot write them through a broader mount. The result reports
  `wrote_workspace=True` when at least one read-write mount was present, and
  `False` when every declared mount was read-only or there were no mounts.
  (NFR-15.7, NFR-15.5)
- **BR-JOB-06** A Job never retries itself. When Fabriek decides to retry, a
  new step attempt creates a new Job with a new execution label. The plugin
  does not count attempts or choose retries. (FR-15.13)
- **BR-JOB-07** A nonzero container exit returns a `BackendResult` with that
  exit code. It is never raised as a generic exception and is never reported as
  success. (FR-15.14)
- **BR-JOB-08** A deadline returns a `BackendResult` with
  `exit_code=None` and `timed_out=True`. It is never reported as success.
  (FR-15.14, NFR-15.10)
- **BR-JOB-09** A Job API failure, pod watch failure, or exec failure raises
  `BackendExecutionError` with the Job and pod named where known.
  (NFR-15.9)
- **BR-JOB-10** Cancellation that wins over a terminal result raises
  `BackendCancelledError` and the active Job is deleted with a bounded
  foreground delete. (FR-15.14, FR-15.30)
- **BR-JOB-11** The Job wait tolerates pod scheduling and volume attach or
  detach delays up to the configured bound. A stuck attach or scheduling
  failure raises a timeout error naming the pod and claim. (NFR-15.8,
  NFR-15.10)
- **BR-JOB-12** The log pump starts before the terminal wait begins and drains
  remaining lines before the result is returned.
  (FR-15.11, FR-15.37)
- **BR-JOB-13** `provision` creates one labelled setup Job with
  `role=provision` and a bounded wait. It returns no verdict and is not counted
  as a step attempt. Every non-empty setup Job mounts the run PVC at the
  workspace root read-write, because the public `provision(command, env)`
  contract has no mount declaration. This is the sole exception to
  strict-by-default step mounts. It marks the workspace as possibly unique and
  resets the successful-export flag. An empty command creates no Job. (FR-15.6,
  FR-15.9, FR-15.12, FR-15.32)
- **BR-JOB-14** The pod terminal mapping covers exit code, termination reason,
  termination message, eviction, and pod failure. An unreadable or contradictory
  terminal state is a loud failure, not a success. (NFR-15.9)

## Logs (BR-LOG)

- **BR-LOG-01** Each session exposes one ordered asynchronous stream of
  `LogEvent` values. The stream is mandatory and is not an optional capability.
  (FR-15.37, FR-15.38)
- **BR-LOG-02** `sequence` is strictly increasing per session and assigned in
  the order lines are observed. No duplicate or decreasing sequence is
  emitted. (FR-15.37)
- **BR-LOG-03** The pod log pump starts before the Job terminal wait begins and
  drains remaining lines before the execution result is returned. On
  re-adoption, it reads the pod's available log from the start where the log
  subresource supports it, then follows; it does not claim to recover lines the
  cluster has already rotated away. (FR-15.37)
- **BR-LOG-04** The final log is retained for the session and run and is
  exposed through the same stream. (FR-15.37, NFR-15.11)
- **BR-LOG-05** Readable lines are mirrored to the existing process console so
  the local graph, stage, history, and fanout surfaces receive progress. No
  second UI or plugin-specific log viewer is started. (NFR-15.11)
- **BR-LOG-06** A log read failure or a stream that closes before the Job ends
  fails the session loudly with `BackendExecutionError`. The plugin never
  produces a silent run. (FR-15.38, NFR-15.9)
- **BR-LOG-07** Credential values, tokens, kubeconfig content, and step
  environment values are redacted before emission. They never appear in a log
  event, error message, command output, or exported file.
  (FR-15.26, FR-15.39, NFR-15.3)

## Cancellation, Orphans, and Cleanup (BR-CANCEL)

- **BR-CANCEL-01** `cancel` deletes the active Job and pod with a bounded
  foreground delete and leaves the workspace intact for export or abandonment.
  When the active Job was adopted from the ledger, the delete uses the ledger
  identity. (FR-15.30, FR-15.32)
- **BR-CANCEL-02** An in-flight `execute` raises `BackendCancelledError` when
  cancellation wins. The shared engine records the run as cancelled.
  (FR-15.14, FR-15.30)
- **BR-CANCEL-03** A cancelled Job is never reported as successful, including
  when the container reached exit code 0 before cancellation was observed.
  (FR-15.14)
- **BR-CANCEL-04** `close` deletes run-scoped resources only when a successful
  export occurred after the last workspace change, including an export that
  reported `exported=False` with no declared changes, or the operator explicitly
  abandoned the workspace. A claim that no Job has ever changed is only a copy
  of the local workspace and may be deleted without an export. (FR-15.12,
  FR-15.32)
- **BR-CANCEL-05** When cleanup is not allowed, `close` preserves the entire run
  resource set: PVC, Jobs, pods, per-execution Secrets, transfer pods, and the
  run NetworkPolicy. It records the preservation in the ledger.
  (FR-15.32)
- **BR-CANCEL-06** Preservation is a successful safety outcome, not a cleanup
  failure. It is reported on the log stream and recorded with the operator
  command that can export or abandon the workspace. (FR-15.32, NFR-15.9)
- **BR-CANCEL-07** Orphan discovery, adoption, reaping, and cleanup are bounded
  by configured timeouts and a grace period. A stuck remote resource never hangs
  the local operator indefinitely. Without a ledger, only resources older than
  the grace period are considered, and the PVC is preserved unless a successful
  export or explicit abandonment is proven. (FR-15.32, NFR-15.10)
- **BR-CANCEL-08** Cleanup and reaping delete only resources matching the full
  run, session, and role identity. A label-only selector is forbidden,
  and no resource from another run or fanout entry is deleted. For an adopted
  resource set, the full identity comes from the ledger; the current session's
  fresh run and session labels are never used to delete it.
  (FR-15.31, FR-15.33, NFR-15.4)
- **BR-CANCEL-09** Re-adoption attaches to a matching active Job instead of
  creating a second Job for the same work. Matching means the same run, step,
  and job role; any other difference fails loudly and preserves. It uses the
  ledger's recorded run and session identity, never relabels the adopted
  resources, and never selects them with the fresh session identity. A preserved
  PVC with no matching active Job is never re-seeded or used for new execution;
  the operator exports or abandons it first. Ambiguous state fails loudly and
  preserves resources rather than guessing. (FR-15.32, FR-15.33)
- **BR-CANCEL-10** The recovery ledger records schema version, cluster
  identity, settings hash, run, session, PVC, workspace policy, resource names,
  export state, and abandonment state. It records no credential, token,
  kubeconfig body, command text, or step environment value.
  (FR-15.26, FR-15.32)
- **BR-CANCEL-11** Close order, when deletion is allowed, is: stop log pumps,
  delete the active Job and pod, delete per-execution Secrets, delete transfer
  pods, delete the run NetworkPolicy, then delete the PVC. Every deletion uses
  the full run, session, and role selector; for an adopted set, the selector
  comes from the ledger identity. A session that adopted a prior set may delete
  two full identity sets, the ledger set and its own, and never mixes them into a
  label-only selector. (FR-15.12, FR-15.33)
- **BR-CANCEL-12** `close` is idempotent. A second close performs no additional
  deletion and does not change the recorded outcome. It stops the reference
  heartbeat, drains and deletes the reference, stops the run heartbeat, then
  releases the run Lease and the local guard. Every delete is fenced
  immediately before the call; a failed fence preserves the resource set for
  the reaper. A quarantined PVC is preserved, never deleted by close.
  (FR-15.12)
- **BR-CANCEL-13** Cleanup failures are aggregated into one
  `BackendCleanupError` naming each resource and reason. The original run
  outcome is not overwritten. (NFR-15.9, FR-15.32)
- **BR-CANCEL-14** Egress proxy resources are profile-scoped. A run's `close`
  never deletes them because another run may share the profile. The operator
  CLI prunes a profile only when no live run reference names it and no run
  Lease is held; it checks live references, held run Leases, and active Jobs,
  never a configured-profile snapshot. (FR-15.33)
- **BR-CANCEL-15** `OperatorCli workspace export` re-adopts a preserved PVC,
  exports it, and then deletes the preserved run resources.
  `OperatorCli workspace abandon` records explicit abandonment and deletes them
  without an export. Both acquire the run Lease and start a heartbeat before
  loading the ledger, call `load_verified` after acquisition, assert the entry
  run matches `--run`, fence before each delete, refuse a quarantined ledger
  with the `workspace reset --run` instruction, and treat an `OrphanReport`
  failure as `FAIL:` with exit 1. Both paths use the full identity selector.
  (FR-15.32)

## Fanout (BR-FAN)

- **BR-FAN-01** One backend selection applies to the whole fanout invocation.
  The local parent resolves it once and passes the same selection to every
  child. (FR-15.35)
- **BR-FAN-02** Each fanout entry opens its own session with its own run id,
  session id, PVC, labelled Jobs, log stream, retry accounting, and cleanup
  set. (FR-15.34)
- **BR-FAN-03** One entry failure does not stop sibling entries unless the
  operator cancels the fanout. Each child reports its own facts to the local
  parent. (FR-15.36)
- **BR-FAN-04** The local fanout parent, local run store, and local view model
  remain authoritative. There is no cluster fanout parent, remote run store, or
  cluster-served page. (FR-15.10, FR-15.34)
- **BR-FAN-05** Mixed-backend fanout is out of scope. Every entry uses the same
  selected backend. (FR-15.35)
- **BR-FAN-06** Entry run IDs and labels differ because each entry has a
  different checkpoint thread ID and entry label. Fanout may reuse a worktree;
  the run ID is the identity. Cleanup never crosses entry boundaries.
  (FR-15.33, FR-15.34)
- **BR-FAN-07** A two-child private-repository fanout is release evidence, not
  an optional example. One child failure must leave the sibling running and the
  local landing page authoritative. (FR-15.41)

## Configuration and Authentication (BR-CONF)

- **BR-CONF-01** `PluginConfig` is the only configuration source. It is built
  from the explicit pipeline `backend_config` block, is immutable, and is
  validated by the plugin. Unknown keys fail loudly.
  (FR-15.23, NFR-15.3)
- **BR-CONF-02** Required keys are exactly one of `kubeconfig` or
  `kubeconfig_content`, plus `namespace`, `storage_class`, `image`, and
  `transfer_image`. Supplying both kubeconfig sources is a loud configuration
  error. (FR-15.23)
- **BR-CONF-03** Optional keys cover `context`, `workspace_size`,
  `workspace_mount_path`, `service_account`, `image_pull_secrets`, resource
  requests and limits, timeout bounds, `egress_profile`, `egress_profiles`,
  `proxy_image`, `proxy_port`, `workspace_retention`, `commit_archive`,
  and `labels`. Storage class, namespace, context, egress profile,
  and workspace size are explicit; no AKS-only resource name or storage
  behavior is hardcoded beyond documented defaults. (FR-15.23, NFR-15.13)
- **BR-CONF-04** Images must be digest-pinned. A mutable tag is rejected before
  any Job is created. (NFR-15.5)
- **BR-CONF-05** Kubeconfig content, tokens, certificates, and keys are never
  logged and never appear in an error message. `ClusterCredentials.__repr__` is
  redacted. (FR-15.26, NFR-15.3)
- **BR-CONF-06** The plugin never reads `KUBECONFIG`, never merges
  `os.environ`, never reads a worker environment, and never accepts a Fabriek
  control-plane token. (FR-15.24, NFR-15.3)
- **BR-CONF-07** A missing, unreadable, invalid, or unreachable kubeconfig
  raises `BackendAuthenticationError` before execution. It is not retried as a
  transient execution failure. (FR-15.24)
- **BR-CONF-08** The plugin owns authentication and credential lifetime.
  Fabriek does not authenticate to AKS, hold cloud credentials, refresh tokens,
  or log credential values. (FR-15.25)
- **BR-CONF-09** The operator namespace must be labelled for the restricted Pod
  Security Standard. A namespace that does not satisfy the boundary fails with
  `BackendConfigurationError` before the first Job. (NFR-15.5)
- **BR-CONF-10** Permissions are namespace-scoped for Jobs, pods, PVCs,
  NetworkPolicies, logs, and transfer operations. The plugin never requires
  cluster-admin, cluster-wide Secret access, or cluster-wide resource deletion.
  (NFR-15.4)
- **BR-CONF-11** An explicit `workspace_size` is validated against the filtered
  estimate. A value smaller than the estimate fails loudly with both values
  named. (FR-15.18)
- **BR-CONF-12** `egress_profile` must name a configured operator profile. An
  unknown profile fails loudly, and no pipeline value is converted into a raw
  target list. (FR-15.28, NFR-15.13)
- **BR-CONF-13** The plugin validates namespace, storage class, PSA labels,
  service account, NetworkPolicy capability, image pull access, and version
  compatibility before execution. `OperatorCli doctor` reports each check as a
  pass or fail line. (NFR-15.4, FR-15.40)

## Versioning (BR-VER)

- **BR-VER-01** The provider declares `api_version` as the public plugin API
  major, currently `1`, and Fabriek checks it at load time. (FR-15.5,
  NFR-15.1)
- **BR-VER-02** The plugin declares its supported Fabriek distribution range.
  Fabriek checks it at registration and again at open. An incompatible version
  raises `BackendVersionError` naming the plugin and both versions.
  (FR-15.5, NFR-15.1)
- **BR-VER-03** Fabriek accepts the same public API major and every supported
  minor release on that major. A minor upgrade within the supported range
  remains usable. (NFR-15.1)
- **BR-VER-04** The plugin requires the core-supplied workspace policy handoff.
  When the installed Fabriek does not supply it, the plugin refuses to run and
  names the supported Fabriek range. It never silently copies caches or the
  state directory into the PVC as a fallback. (FR-15.16, NFR-15.1)
- **BR-VER-05** The plugin is installed and versioned independently from
  Fabriek. Its release version is not tied to the Fabriek release version.
  (FR-15.40)
- **BR-VER-06** Documentation publishes the supported Fabriek and plugin API
  version matrix. (FR-15.40, NFR-15.14)

## Security and Egress (BR-SEC)

- **BR-SEC-01** Egress uses named operator profiles only. Raw CIDR blocks,
  wildcards, and pipeline-supplied host lists are rejected.
  (FR-15.28)
- **BR-SEC-02** Profiles reject loopback, link-local, cluster-internal names,
  the cloud metadata address, NAT64, 6to4, and Teredo ranges.
  (FR-15.28)
- **BR-SEC-03** One trusted proxy Deployment, Service, and ConfigMap exists per
  profile, keyed by the profile digest, with a pinned image, non-root user,
  read-only root filesystem, dropped capabilities, and no payload logging.
  (FR-15.27)
- **BR-SEC-04** One NetworkPolicy per run denies ingress and egress by default,
  allows DNS to the cluster DNS pods, and allows only the selected profile's
  proxy and port. It is created before the first Job and deleted with the run
  unless the run resource set is preserved. (FR-15.27, NFR-15.6)
- **BR-SEC-05** The selected egress profile is run-wide because the release has
  one per-run NetworkPolicy. A step whose egress facts do not match the selected
  profile fails with `BackendConfigurationError` instead of widening or
  narrowing the run. (FR-15.27)
- **BR-SEC-06** A NetworkPolicy-capable CNI is a hard prerequisite. A cluster
  without policy enforcement is not a supported deployment, and `doctor`
  reports the capability. (FR-15.27, FR-15.40)
- **BR-SEC-07** Execution pods run non-root with `RuntimeDefault` seccomp, no
  privilege escalation, no privileged containers, all capabilities dropped, a
  read-only root filesystem where feasible, and no host path, host network,
  host PID, or host IPC. (NFR-15.5)
- **BR-SEC-08** Pods set `automountServiceAccountToken: false` and use a
  namespace-scoped service account with no permissions.
  (NFR-15.4)
- **BR-SEC-09** Kubernetes API traffic uses TLS. Storage encryption is
  inherited from the operator-selected storage class, and the plugin creates no
  unencrypted storage of its own. (NFR-15.3, NFR-15.8)
- **BR-SEC-10** The plugin reads no arbitrary cluster Secret. It creates and
  reads only its own per-execution Secrets and deletes them with their Jobs.
  (NFR-15.4, NFR-15.3)
- **BR-SEC-11** The plugin is trusted in-process code with the operator's
  privileges. Execution pods are isolated by Kubernetes security controls and
  the egress boundary. The trust boundary is documented and not presented as a
  sandbox for the plugin itself. (FR-15.40)
- **BR-SEC-12** Pipeline input selects only a profile name. It never becomes a
  raw target list or a firewall rule. (FR-15.28)

## Error Handling (BR-ERR)

- **BR-ERR-01** Every expected failure maps to one public error subclass:
  `BackendConfigurationError`, `BackendAuthenticationError`,
  `BackendVersionError`, `BackendCapabilityError`, `BackendExecutionError`,
  `BackendTimeoutError`, `BackendCancelledError`, or `BackendCleanupError`.
  (FR-15.6, NFR-15.9)
- **BR-ERR-02** No plugin failure is converted into a successful result. A
  nonzero exit, timeout, cancellation, missing capability, missing log stream,
  or cleanup failure stays visible. (FR-15.14, NFR-15.9)
- **BR-ERR-03** A failed export raises `BackendExecutionError`. The plugin does
  not report success after a partial local write and does not delete the remote
  copy. (FR-15.20, NFR-15.9)
- **BR-ERR-04** A session that cannot expose an ordered log stream fails before
  prepare or execute. (FR-15.38, NFR-15.9)
- **BR-ERR-05** Missing or invalid credentials fail before execution and are
  not retried as transient. (FR-15.24, NFR-15.9)
- **BR-ERR-06** A cleanup failure is reported without overwriting the original
  run failure or the successful execution outcome. (NFR-15.9)
- **BR-ERR-07** Every bounded wait that expires raises or returns a timeout that
  names the operation and the bound. It never hangs the local operator.
  (NFR-15.10)
- **BR-ERR-08** Ambiguous recovery state, including a conflicting ledger entry
  or an unreadable PVC owner, fails loudly and preserves resources.
  (FR-15.32, NFR-15.9)
- **BR-ERR-09** Error messages name the configuration key, resource, or
  operation, never the credential value. (FR-15.26, NFR-15.3)
- **BR-ERR-10** When cancellation and a terminal result race, cancellation wins
  for the local run and the Job is not reported as successful.
  (FR-15.14, NFR-15.9)

## Evidence and Release (BR-EVID)

- **BR-EVID-01** Unit tests use a fake Kubernetes client and cover settings,
  identity and labels, archive filters, manifests, Job state mapping, log
  ordering, export mirror behaviour, cleanup selection, and the error taxonomy.
  (FR-15.41, NFR-15.12)
- **BR-EVID-02** Kind integration tests use a real API server and cover real
  Jobs, PVCs, NetworkPolicies, transfer, cancellation, and orphan recovery.
  (FR-15.41, FR-15.42, NFR-15.12)
- **BR-EVID-03** Release evidence includes a real AKS smoke test with a real
  LLM step, the operator kubeconfig, a digest-pinned image, a selected egress
  profile, and a verified workspace export. (FR-15.41)
- **BR-EVID-04** Release evidence includes a two-child private-repository
  fanout where each child opens its own session and PVC, one child failure does
  not stop the sibling, and the local fanout page remains the view.
  (FR-15.41, FR-15.34)
- **BR-EVID-05** Hypothesis property tests cover pure mappings, profile
  parsing, label and resource identity invariants, archive metadata round
  trips, export round trips where applicable, and workspace size calculations.
  (NFR-15.16)
- **BR-EVID-06** The existing `/qa-regression` command is adapted for local
  checks. Kind is the required local Kubernetes environment; minikube is not
  required. (FR-15.42)
- **BR-EVID-07** The public conformance seam runs against the plugin, including
  the empty-workspace case and the `conformance_missing_credential` hook, and
  passes before release. (FR-15.6, NFR-15.1)
- **BR-EVID-08** Documentation covers installation, registration through
  `extensions:`, `backend_config`, kubeconfig and cluster prerequisites,
  storage class and workspace size, egress profiles, cleanup and abandonment,
  troubleshooting, and the supported version matrix.
  (FR-15.40, NFR-15.14)

## Packaging, Imports, and Compatibility (BR-PKG)

- **BR-PKG-01** The backend is a separate private Python distribution with its
  own repository, lock file, Kubernetes client, manifests, tests, and
  documentation. It is not vendored into the main Fabriek distribution.
  (FR-15.1)
- **BR-PKG-02** Production plugin modules import only `fabriek.plugin` from
  Fabriek. They do not import `fabriek.engine`, `fabriek.core`,
  `fabriek.backends`, `fabriek.viz`, or `fabriek.reporting`.
  (FR-15.2)
- **BR-PKG-03** The plugin carries its own Kubernetes client and manifests.
  Only the `ClusterGateway` module imports the client. Fabriek core gains no
  Kubernetes import, client dependency, manifest, or backend-specific command
  path. (FR-15.3, NFR-15.2)
- **BR-PKG-04** Registration uses an explicit `module:Class` ref in the
  pipeline `extensions:` list and the public `add_backend(provider)` registry
  method. There is no Python entry-point discovery.
  (FR-15.4)
- **BR-PKG-05** Docker remains the built-in default backend. Adding the plugin
  does not change the existing Docker journey, pipeline format, CLI
  invocation, local fanout, or local viz. (FR-15.45, NFR-15.15)
- **BR-PKG-06** The first release is topology B only: no long-lived Kubernetes
  control plane, submission API, worker claim loop, durable cluster queue,
  remote run store, cluster viz, or cluster fanout parent.
  (FR-15.7, FR-15.8)
- **BR-PKG-07** Cloud fanout, cloud-served viz, a hosted service, multi-tenancy,
  topology A, and a remote durable queue are out of scope for this unit.
  (FR-15.44)
- **BR-PKG-08** The first release supports a single operator role using locally
  stored credentials from one or more machines with network and credential
  access to the cluster. The Kubernetes run Lease keyed by run ID is the
  cross-machine authority; the local workspace guard is same-machine only. The
  local fanout parent, local run store, and local view model remain
  authoritative. (FR-15.43)
- **BR-PKG-09** No code is copied from the unit-6 proof-of-concept branch. Its
  security and egress work is a design reference only and is reimplemented
  against the public contract. (FR-15.29)
- **BR-PKG-10** A release check scans `src/fabriek` for Kubernetes imports and
  the plugin tree for forbidden Fabriek imports. Both checks are release gates.
  (FR-15.2, FR-15.3, NFR-15.2)

## Requirements Traceability

The table covers all 61 identifiers: FR-15.1 through FR-15.45 and NFR-15.1
through NFR-15.16.

| Requirement | Rules |
|---|---|
| FR-15.1 | BR-PKG-01 |
| FR-15.2 | BR-PKG-02, BR-PKG-10 |
| FR-15.3 | BR-PKG-03, BR-PKG-10 |
| FR-15.4 | BR-PKG-04 |
| FR-15.5 | BR-VER-01, BR-VER-02, BR-SESS-02 |
| FR-15.6 | BR-SESS-05, BR-SESS-07, BR-SESS-12, BR-ERR-01, BR-EVID-07 |
| FR-15.7 | BR-PKG-06, BR-PKG-08 |
| FR-15.8 | BR-PKG-06 |
| FR-15.9 | BR-SESS-03, BR-SESS-06, BR-SESS-08, BR-JOB-13 |
| FR-15.10 | BR-SESS-03, BR-FAN-04 |
| FR-15.11 | BR-JOB-01, BR-JOB-12, BR-SESS-11 |
| FR-15.12 | BR-SESS-04, BR-SESS-09, BR-WS-13, BR-WS-15, BR-WS-16, BR-CANCEL-04, BR-CANCEL-11, BR-CANCEL-12 |
| FR-15.13 | BR-JOB-02, BR-JOB-06, BR-SESS-08 |
| FR-15.14 | BR-JOB-07, BR-JOB-08, BR-JOB-10, BR-CANCEL-03, BR-ERR-02, BR-ERR-10 |
| FR-15.15 | BR-WS-01, BR-WS-14 |
| FR-15.16 | BR-WS-02, BR-WS-03, BR-WS-06, BR-WS-07, BR-WS-18, BR-VER-04 |
| FR-15.17 | BR-WS-04, BR-WS-05 |
| FR-15.18 | BR-WS-08, BR-WS-09, BR-CONF-11 |
| FR-15.19 | BR-WS-17 |
| FR-15.20 | BR-WS-10, BR-WS-11, BR-WS-12, BR-WS-18, BR-ERR-03 |
| FR-15.21 | BR-WS-14 |
| FR-15.22 | BR-WS-10 |
| FR-15.23 | BR-CONF-01, BR-CONF-02, BR-CONF-03, BR-SESS-02, BR-WS-05 |
| FR-15.24 | BR-CONF-06, BR-CONF-07, BR-ERR-05 |
| FR-15.25 | BR-CONF-08, BR-SESS-02 |
| FR-15.26 | BR-JOB-04, BR-LOG-07, BR-CANCEL-10, BR-CONF-05, BR-ERR-09 |
| FR-15.27 | BR-SESS-09, BR-SEC-03, BR-SEC-04, BR-SEC-05, BR-SEC-06 |
| FR-15.28 | BR-SEC-01, BR-SEC-02, BR-SEC-12, BR-CONF-12 |
| FR-15.29 | BR-PKG-09 |
| FR-15.30 | BR-SESS-01, BR-CANCEL-01, BR-CANCEL-02 |
| FR-15.31 | BR-SESS-10, BR-CANCEL-08 |
| FR-15.32 | BR-WS-15, BR-WS-16, BR-CANCEL-04, BR-CANCEL-05, BR-CANCEL-06, BR-CANCEL-07, BR-CANCEL-09, BR-CANCEL-13, BR-CANCEL-15, BR-ERR-08 |
| FR-15.33 | BR-SESS-11, BR-CANCEL-08, BR-CANCEL-09, BR-CANCEL-11, BR-CANCEL-14, BR-FAN-06 |
| FR-15.34 | BR-SESS-01, BR-FAN-02, BR-FAN-04, BR-FAN-06, BR-EVID-04 |
| FR-15.35 | BR-FAN-01, BR-FAN-05 |
| FR-15.36 | BR-FAN-03 |
| FR-15.37 | BR-JOB-12, BR-LOG-01, BR-LOG-02, BR-LOG-03, BR-LOG-04 |
| FR-15.38 | BR-LOG-01, BR-LOG-06, BR-ERR-04 |
| FR-15.39 | BR-LOG-07 |
| FR-15.40 | BR-VER-05, BR-VER-06, BR-CONF-13, BR-SEC-06, BR-SEC-11, BR-EVID-08 |
| FR-15.41 | BR-EVID-01, BR-EVID-02, BR-EVID-03, BR-EVID-04, BR-FAN-07 |
| FR-15.42 | BR-EVID-02, BR-EVID-06 |
| FR-15.43 | BR-PKG-06, BR-PKG-08, BR-FAN-04 |
| FR-15.44 | BR-PKG-07 |
| FR-15.45 | BR-PKG-05 |
| NFR-15.1 | BR-VER-01, BR-VER-02, BR-VER-03, BR-VER-04, BR-EVID-07 |
| NFR-15.2 | BR-PKG-03, BR-PKG-10 |
| NFR-15.3 | BR-CONF-01, BR-CONF-05, BR-CONF-06, BR-CONF-08, BR-LOG-07, BR-JOB-04, BR-WS-05, BR-SEC-09, BR-SEC-10, BR-ERR-09 |
| NFR-15.4 | BR-CONF-04, BR-CONF-10, BR-CONF-13, BR-SEC-08, BR-SEC-10, BR-CANCEL-08 |
| NFR-15.5 | BR-CONF-09, BR-SEC-07, BR-JOB-05 |
| NFR-15.6 | BR-SEC-04, BR-SEC-05, BR-SEC-06 |
| NFR-15.7 | BR-WS-02, BR-WS-07, BR-WS-12, BR-WS-18, BR-JOB-05 |
| NFR-15.8 | BR-SESS-04, BR-WS-01, BR-WS-08, BR-WS-09, BR-JOB-11, BR-SEC-09 |
| NFR-15.9 | BR-SESS-05, BR-SESS-09, BR-JOB-09, BR-JOB-14, BR-CANCEL-06, BR-CANCEL-13, BR-ERR-01, BR-ERR-02, BR-ERR-03, BR-ERR-04, BR-ERR-05, BR-ERR-06, BR-ERR-08, BR-ERR-10 |
| NFR-15.10 | BR-JOB-03, BR-JOB-08, BR-JOB-11, BR-CANCEL-07, BR-ERR-07 |
| NFR-15.11 | BR-LOG-04, BR-LOG-05 |
| NFR-15.12 | BR-EVID-01, BR-EVID-02 |
| NFR-15.13 | BR-CONF-03, BR-CONF-12 |
| NFR-15.14 | BR-VER-06, BR-EVID-08 |
| NFR-15.15 | BR-PKG-05 |
| NFR-15.16 | BR-EVID-05 |
