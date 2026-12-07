# Functional Design Plan - Unit 15 (Kubernetes/AKS External Plugin)

**Stage**: CONSTRUCTION - Functional Design

**Status**: APPROVED (2026-12-07T18:58:34Z). User: "approved". Q-FD1 to Q-FD6 answered A; artifacts generated and validated.

**Inputs**:
- `aidlc-docs/inception/requirements/unit-15-requirements.md` (approved)
- `aidlc-docs/inception/application-design/` (approved)
- `aidlc-docs/inception/plans/execution-plan.md` (approved)
- `aidlc-docs/unit-15-intent-kubernetes-aks-backend.md`

**Scope**: Unit 15 is a private, client-owned Kubernetes/AKS backend plugin. Fabriek core owns pipeline traversal, retries, verdicts, run state, fanout grouping, and view models. The plugin owns Kubernetes execution mechanics, workspace materialisation, credentials, egress resources, and cleanup. Functional Design defines the plugin domain model, invariants, state transitions, and error rules. It does not implement Kubernetes.

## Design Plan Checklist

- [x] Q-FD1 answered: workspace policy ownership
- [x] Q-FD2 answered: session and resource aggregate
- [x] Q-FD3 answered: import, export, and preservation rules
- [x] Q-FD4 answered: Job lifecycle, logs, cancellation, and orphan recovery
- [x] Q-FD5 answered: fanout identity and local view behavior
- [x] Q-FD6 answered: configuration, versioning, and evidence rules
- [x] Generate `domain-entities.md`
- [x] Generate `business-rules.md`
- [x] Generate `business-logic-model.md`
- [x] Generate `frontend-components.md`
- [x] Validate FR-15.x, NFR-15.x, and application-design traceability
- [x] Present the Functional Design approval gate

## Domain Exposition Questions

### Q-FD1. Workspace policy ownership

The application design uses `BackendOpenRequest.metadata["workspace_policy"]` for the resolved workspace filter. The core already owns pipeline configuration and the prepared workspace.

A) Core resolves the filtered workspace policy from `PipelineConfig.caches`, `sync_excludes`, gitignored paths, and VCS metadata, then passes a backend-neutral mapping in `BackendOpenRequest.metadata`. The plugin consumes it and never parses the pipeline. (Recommended)

B) The plugin reads `pipeline.yaml` and resolves cache, sync-exclude, and ignore rules itself.

C) The operator supplies a separate workspace filter file outside the pipeline.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Core resolves the workspace policy from PipelineConfig.caches, sync_excludes, gitignored paths, and VCS metadata, then passes a backend-neutral mapping in BackendOpenRequest.metadata["workspace_policy"]; the plugin consumes it and never parses pipeline.yaml.

### Q-FD2. Session and resource aggregate

A `KubernetesBackendSession` owns one run or fanout entry. It must define what resources belong to the session, when they are created, and when they are removed.

A) The session aggregate owns the Kubernetes client, namespace, one ReadWriteOnce PVC, the active Job, log stream, and cleanup state. Each prepared execute creates one Job; the session never owns pipeline traversal or retries. (Recommended)

B) Each Job owns its own PVC and session state.

C) The provider owns a long-lived shared session across runs.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. The session aggregate owns the Kubernetes client, namespace, one ReadWriteOnce PVC, the active Job, the log stream, and cleanup state. Each prepared execute creates one Job. The session never owns pipeline traversal or retries.

### Q-FD3. Import, export, and preservation rules

The per-run PVC is the only remote workspace copy between steps. Export may be called before a marked host action and at run end; it may be called multiple times.

A) Import is an idempotent filtered archive into the PVC. Export is idempotent, streams the workspace, and reports success or raises. A failed export never reports success and never deletes the only remote copy. Local mirror writes are applied only after a successful transfer or staged and swapped. (Recommended)

B) Export writes directly into the local workspace and leaves partial files on failure.

C) Close deletes the PVC regardless of export outcome.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Import is an idempotent filtered archive into the PVC. Export is idempotent, streams the workspace, and reports success or raises. A failed export never reports success and never deletes the only remote copy. Local mirror writes are applied only after a successful transfer or staged and swapped.

### Q-FD4. Job lifecycle, logs, cancellation, and orphan recovery

The shared engine owns attempts and retry routing. Kubernetes Jobs must report execution facts and logs without becoming a second orchestrator.

A) Each Job has zero retries. The plugin streams ordered `LogEvent` values, returns the Job exit status as a backend result, deletes the active Job on cancel, and reaps labelled orphans with a bounded timeout. Close removes resources only after successful export or explicit abandonment. (Recommended)

B) Use Kubernetes Job retries and let Kubernetes decide execution attempts.

C) Do not stream logs; return them only after the Job finishes.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Each Job has zero retries. The plugin streams ordered LogEvent values, returns the Job exit status as a backend result, deletes the active Job on cancel, and reaps labelled orphans with a bounded timeout. Close removes resources only after successful export or explicit abandonment.

### Q-FD5. Fanout identity and local view behavior

One backend serves the whole fanout. The local parent opens one session per entry and the local view model remains the operator view.

A) Each entry has an independent run ID, session, PVC, Jobs, logs, retries, and cleanup. Entry failure does not stop siblings unless the operator cancels. The local parent and view model remain authoritative. (Recommended)

B) Share one session and PVC across all fanout entries.

C) Move fanout and view serving into the cluster.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Each entry has an independent run ID, session, PVC, Jobs, logs, retries, and cleanup. Entry failure does not stop siblings unless the operator cancels. The local parent and view model remain authoritative.

### Q-FD6. Configuration, versioning, and evidence rules

The plugin is a separate private distribution. The operator supplies explicit `backend_config`; the plugin owns authentication and declares compatibility.

A) `backend_config` carries the kubeconfig path or content, context, namespace, storage class, workspace size, and egress profile. The plugin validates it, owns credentials, declares its Fabriek and plugin API versions, and fails loudly on mismatch. Evidence is fake-client tests, kind integration, real AKS smoke with a real LLM, and a two-child private-repo fanout. (Recommended)

B) Use ambient environment variables and in-cluster identity only.

C) Delegate version negotiation to the plugin's package metadata alone.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. `backend_config` carries the kubeconfig path or content, context, namespace, storage class, workspace size, and egress profile. The plugin validates it, owns credentials, declares its supported Fabriek and plugin API versions, and fails loudly on mismatch. Evidence is fake-client tests, kind integration, real AKS smoke with a real LLM, and a two-child private-repo fanout.

- [x] Functional Design approved (2026-12-07T18:58:34Z).

## Approval Notes

- The public `BackendOpenRequest.metadata["workspace_policy"]` supplier is a Fabriek core prerequisite. The plugin treats a missing policy for a non-empty workspace as a loud failure.
- Storage class expansion is required when a claim must grow, matching application design C10. A configured class that cannot expand is accepted only if the requested size never needs to grow.
- Cross-process re-adoption matches resources by scope, step, and role, then uses the ledger's recorded run and session identity. This is the chosen rule pending implementation confirmation.
- Any Job that mounts the claim read-write, including the provision Job, is treated as making the workspace possibly unique. This prevents discarding provision writes before export.
