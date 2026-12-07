# Unit-15 Requirement Verification Questions

Scope note: Unit 15 is the Kubernetes/AKS backend as a separate distribution. It
consumes the public `fabriek.plugin` contract implemented by unit 14. The
`fanout-unit-6` branch is a spike and design reference only. No code is copied
from it; its solved problems inform the design and its failures are called out
where relevant.

Extension opt-in note: the project-level extension configuration already applies.
This file does not re-ask the extension opt-in questions.

## Q1. Execution topology

The public contract is run-scoped and per-step: Fabriek calls `execute` once for
each prepared step, and the backend returns one result. The plugin must choose
what Kubernetes object holds that work.

A) Local operator process, one Kubernetes Job per step. `execute` creates a Job,
   waits for it, streams logs, and returns the result. `prepare` creates and
   populates the run workspace, and `close` removes run-scoped resources.
   (Recommended)

B) Local operator process, one pod per step without a Job. Simpler RBAC and
   cancellation, but no Kubernetes Job status or built-in pod replacement
   semantics.

C) One long-lived Job or pod per run. A remote process would execute multiple
   steps and would need its own pipeline traversal, which duplicates the shared
   orchestration and violates the unit-7 boundary.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Local operator process, one Kubernetes Job per step. Fabriek runs locally with locally stored AKS credentials, creates and observes the Jobs, streams logs, and returns results. The operator machine must have cluster access.

## Q2. Workspace materialisation

The plugin must get the run's starting files into the cluster and return the
changes after each step. The workspace choice also determines storage class,
access mode, cleanup and export mechanics.

A) A per-run PersistentVolumeClaim with ReadWriteOnce. `prepare` creates it and
   copies or clones the starting workspace; `export` copies changes back through
   a transfer pod; `close` deletes the claim. (Recommended)

B) A Job-local `emptyDir` workspace. Each step starts with a fresh upload or
   clone and uploads artifacts at the end. No PVC, but repeated transfers and
   limited cross-step state.

C) A shared ReadWriteMany claim across runs. Fewer claims, but requires a
   working RWX storage class and adds cross-run isolation risk.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Per-run ReadWriteOnce PersistentVolumeClaim. `prepare` seeds it from the local prepared workspace, `export` writes changed files back to the local workspace, and `close` deletes the claim. The seed is a filtered archive, not a full clone: `.git`, gitignored paths, caches, the state dir, and sync-excludes are excluded. If the local tree is clean and the exact commit is reachable on the remote, `prepare` may download that commit archive from GitHub instead of uploading the tree.

## Q3. Kubernetes credentials

The plugin owns backend authentication. Fabriek passes only explicit
`backend_config` from `pipeline.yaml`; it does not pass environment variables or
its own control-plane token.

A) `backend_config` supplies a kubeconfig path or kubeconfig content plus an
   optional context and namespace. The plugin loads it with the Kubernetes
   client and fails loudly when credentials are missing or invalid.
   (Recommended)

B) The plugin shells out to `az aks get-credentials` or uses an Azure CLI token
   from the operator session. More moving parts and an implicit external state.

C) The plugin expects workload identity or an in-cluster service account. This
   does not fit the first local topology.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. `backend_config` supplies a kubeconfig path or kubeconfig content, plus an optional context and namespace. The plugin loads it with the Kubernetes client and fails loudly when credentials are missing or invalid. Fabriek does not pass environment variables or its own control-plane token.

## Q4. Egress boundary

The unit-6 spike used operator egress profiles, a trusted proxy, and per-run
NetworkPolicies. The plugin must decide whether the first release reimplements
that boundary, delegates it, or omits it.

A) Reimplement the operator-profile and trusted-proxy model cleanly, with a
   per-run NetworkPolicy and a mandatory log stream. Use the spike as a design
   reference, not as copied code. (Recommended)

B) Require the operator to provision namespace egress controls and a proxy
   outside the plugin. The plugin only labels pods and selects a profile.

C) Do not enforce egress in the first release. Document that cluster-level policy
   is the operator's responsibility.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Reimplement the operator-profile and trusted-proxy model cleanly, using native Kubernetes functionality for enforcement: per-run NetworkPolicies and the documented proxy boundary. Keep the mandatory ordered log stream. Use the unit-6 spike as a design reference, not as copied code.

## Q5. Retry ownership

Fabriek already owns pipeline traversal, step retries, attempts and verdicts.
Kubernetes Jobs have their own backoff and retry controls.

A) The plugin sets Kubernetes Job retries to zero. The shared engine owns all
   retries and attempt accounting. (Recommended)

B) The plugin lets the Job retry internally, and Fabriek retries only after the
   Job reports a terminal failure.

C) Both layers retry, with a shared maximum attempt count.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Kubernetes Job retries are set to zero. The shared Fabriek engine owns all retries, attempt accounting, verdicts, and routing. A Job failure is returned as a backend result; the engine decides whether to retry as a new step attempt.

## Q6. Cancellation and orphan recovery

The local operator process can be interrupted, lose its connection, or crash
while a Job is running. The plugin must leave a recoverable state and must not
silently duplicate work.

A) One session per run. `cancel` deletes the active Job or pod. The plugin labels
   all resources with the run and session identity and can re-adopt or clean up
   matching orphaned resources on the next attempt. (Recommended)

B) No re-adoption. Cancellation deletes the active object, and any orphaned
   resource requires manual cleanup.

C) A long-lived controller or remote durable status owns re-adoption, which
   moves the design toward topology A.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. One session per run. `cancel` deletes the active Job or pod. All run resources are labelled with the run and session identity. The plugin can re-adopt or clean up matching orphaned resources on the next attempt, without creating a second job for the same work.

## Q7. Workspace export

The plugin must return step changes before Fabriek commits, reviews or displays
the run.

A) Export the full run workspace as an archive and mirror it into the local
   workspace, with deletion semantics that match the current shared sync-back
   behavior. (Recommended)

B) Export only a computed changed-file set. Smaller payload, but requires a
   reliable baseline and rename/deletion handling.

C) Export only declared artifacts. Step edits to ordinary files are not returned.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Export the full run workspace as one archive at run end and before a host-side built-in action that reads the workspace, currently commit. It is not called after every step. Each step Job mounts the same per-run PVC, so step changes persist in the workspace. Multiple export calls are idempotent. The final export runs after the pipeline and before close, including failure and cancellation paths when the local process survives. A failed export, missing workspace_export capability, or export that was never attempted must not lead to close deleting the only copy; close preserves the workspace until a successful export or explicit abandonment. The archive may be streamed internally and export progress may be emitted on the log stream, but there is no separate streaming export API. Apply the local mirror using the existing shared sync-back declared-rw paths and excludes; do not delete untracked local files outside that policy, and never touch .git.

## Q8. Logs and progress

Streaming logs are mandatory in the public contract. The existing local viz
expects an ordered event stream.

A) Stream Kubernetes pod logs live, convert them into ordered `LogEvent` values,
   and retain the final log for the run. (Recommended)

B) Collect logs only after the pod completes. Simpler, but the live graph and
   stage view lose progress.

C) Rely only on Kubernetes events and Job status, without container logs.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Stream Kubernetes pod logs live, convert them into ordered `LogEvent` values, and retain the final log for the run.

## Q9. Fanout semantics

Fabriek selects one backend for the whole fanout. The local parent is the only
orchestrator in this unit.

A) The local parent launches independent child sessions through the plugin. Each
   entry has its own run and cluster resources; one child failure does not stop
   siblings unless the operator cancels. (Recommended)

B) One Kubernetes Job represents the whole fanout and a remote worker executes
   the children.

C) The first child failure aborts the whole fanout.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. The local parent launches independent child sessions through the plugin. Each fanout entry has its own run, BackendSession, PVC, labelled Jobs, log stream, retry accounting, and cleanup scope; one entry failure does not stop siblings unless the operator cancels.

## Q10. Cleanup and retention

Cluster resources must not survive a run indefinitely, and cleanup must not
delete another run's resources.

A) The plugin labels Jobs, pods, PVCs, NetworkPolicies and transfer resources
   with the run and session identity. `close` deletes them, and a later attempt
   can reap labelled orphans with a bounded timeout. (Recommended)

B) Rely on Kubernetes TTL controllers or Job garbage collection.

C) Leave cleanup to the operator and document the required manual steps.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. The plugin labels Jobs, pods, PVCs, NetworkPolicies, and transfer resources with the run and session identity. `close` deletes them, and a later attempt can reap labelled orphans with a bounded timeout.

## Q11. Verification and release evidence

The plugin is a separate distribution and must prove both conformance and real
cluster behavior.

A) Unit tests with a fake Kubernetes client, kind integration tests, a real AKS
   smoke test with a real LLM step, and a two-child private-repo fanout. All are
   release evidence. (Recommended)

B) Unit tests and kind integration, with real AKS optional.

C) Unit tests with a fake client only.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Unit tests with a fake Kubernetes client, kind integration tests, a real AKS smoke test with a real LLM step, and a two-child private-repo fanout are release evidence. Adapt the existing /qa-regression command for the local checks. Use kind for local Kubernetes QA because the repository already uses kind; minikube is optional, not required.

## Q12. Packaging and registration

The plugin is a separate release, not code inside the main distribution.

A) A separate Python distribution that depends on `fabriek` for
   `fabriek.plugin`, carries its own `kubernetes` client dependency and
   manifests, registers through explicit `module:Class` in `extensions:`, and
   declares its supported Fabriek and plugin API versions. (Recommended)

B) A standalone CLI script run outside the Fabriek plugin loader.

C) A module vendored into the main Fabriek distribution.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. A separate Python distribution that depends on `fabriek` for `fabriek.plugin`, carries its own `kubernetes` client dependency and manifests, registers through explicit `module:Class` in `extensions:`, and declares its supported Fabriek and plugin API versions.

## Q13. First-release scope

The intent defers topology A and cloud-served fanout and viz. The first release
still needs an explicit scope boundary.

A) Topology B only: local operator, local fanout parent, local viz, local run
   store authoritative, single operator. No cloud fanout, cloud viz, hosted
   service, multi-tenancy or topology A. (Recommended)

B) Include a cloud-served fanout page or cloud viz in the first release.

C) Include the topology A control plane in the first release.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Topology B only: local operator, local fanout parent, local viz, local run store authoritative, single operator. No cloud fanout, cloud viz, hosted service, multi-tenancy, or topology A.
