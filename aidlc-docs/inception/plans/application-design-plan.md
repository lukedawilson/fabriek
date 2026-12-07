# Application Design Plan - Unit 15 (Kubernetes/AKS External Plugin)

**Stage**: INCEPTION - Application Design

**Status**: APPROVED (2026-12-07T18:29:11Z). User: "approved".

**Inputs**:
- `aidlc-docs/inception/requirements/unit-15-requirements.md` (approved)
- `aidlc-docs/inception/plans/execution-plan.md` (approved)
- `aidlc-docs/unit-15-intent-kubernetes-aks-backend.md`
- The unit-6 proof of concept is a design spike only. No code is copied.

**Scope note**: Unit 15 is an external Python distribution. Fabriek core owns
orchestration, retries, verdicts, fanout grouping, run state, and view models.
The plugin owns Kubernetes execution mechanics, workspace materialisation,
credentials, egress resources, and cleanup. Application Design names the
components, public seams, and dependency direction. Functional Design owns the
domain model and invariants.

## Artifact Handling

The approved unit-14 application-design artifacts were archived under
`aidlc-docs/inception/application-design/archive/unit-14/`. The unit-14 plan was
archived as `application-design-plan-unit-14-archived.md`. New unit-15 artifacts
will be written under `aidlc-docs/inception/application-design/`.

## Design Plan Checklist

- [x] Q-AD1 answered: package and dependency boundary
- [x] Q-AD2 answered: provider and session ownership
- [x] Q-AD3 answered: configuration and credential handoff
- [x] Q-AD4 answered: workspace import and export
- [x] Q-AD5 answered: Kubernetes resource model and labels
- [x] Q-AD6 answered: egress, network, and security boundary
- [x] Q-AD7 answered: logs, cancellation, orphan recovery, cleanup
- [x] Q-AD8 answered: fanout and local view behavior
- [x] Q-AD9 answered: packaging, documentation, and verification
- [x] Generate `components.md`
- [x] Generate `component-methods.md`
- [x] Generate `services.md` as a descent audit
- [x] Generate `component-dependency.md`
- [x] Generate `application-design.md`
- [x] Validate every FR-15.x and NFR-15.x
- [x] Present the Application Design approval gate

## Domain Exposition Questions

### Q-AD1. Package and dependency boundary

The plugin cannot import `fabriek.core`, `fabriek.engine`, or
`fabriek.backends`. It receives only the public `fabriek.plugin` surface.

A) Build a separate `fabriek-kubernetes` Python distribution in its own
   repository. It depends on `fabriek` for `fabriek.plugin`, carries its own
   Kubernetes client and manifests, and contains no Kubernetes code in core.
   (Recommended)

B) Put the Kubernetes implementation in a subpackage of the main `fabriek`
   distribution and rely on import rules to keep it out of core.

C) Build a separate repository that vendors a copy of `fabriek.plugin`.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Build a separate private, client-owned `fabriek-kubernetes` Python distribution in its own repository. It depends on `fabriek` only for `fabriek.plugin`, carries its own Kubernetes client and manifests, and contains no Kubernetes code in Fabriek core. It is not an open-source deliverable and need not be published publicly; the client owns the repository and package.


### Q-AD2. Provider and session ownership

The public contract has one provider per backend family and one run-scoped
session per run. The plugin must decide where Kubernetes state lives.

A) A `KubernetesBackendProvider` opens one `KubernetesBackendSession` per run or
   fanout entry. The session owns the client, namespace, PVC, one Job per step,
   log stream, and cleanup. The shared engine owns all orchestration and retry
   routing. (Recommended)

B) A provider creates a fresh session for every step, with no session-scoped
   state.

C) A long-lived controller or operator owns Jobs and sessions, recreating a
   second control plane.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. A `KubernetesBackendProvider` opens one `KubernetesBackendSession` per run or fanout entry. The session owns the Kubernetes client, namespace, PVC, one Job per step, log stream, and cleanup. The shared engine owns orchestration and retry routing, matching the Docker run-scoped session model.

### Q-AD3. Configuration and credential handoff

The plugin owns authentication. Fabriek passes only `backend_config` from
`pipeline.yaml`; it never injects environment variables or its control-plane
token.

A) `backend_config` carries a kubeconfig path or content plus optional context,
   namespace, storage class, workspace size, and egress profile. The plugin
   validates it, loads the Kubernetes client, and fails loudly when credentials
   are missing or invalid. (Recommended)

B) The plugin reads kubeconfig or Azure credentials from the operator
   environment.

C) Fabriek resolves the AKS credentials and passes resolved secrets to the
   plugin.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. `backend_config` supplies a kubeconfig path or content, plus optional context, namespace, storage class, workspace size, and egress profile. The plugin validates the configuration, loads the Kubernetes client, owns authentication, and fails loudly when credentials are missing or invalid. It receives no inherited environment and no Fabriek control-plane token.

### Q-AD4. Workspace import and export

Each step Job must see the same evolving workspace, and the host must see the
changes before a marked host action and at the end of the run.

A) One per-run ReadWriteOnce PVC, seeded from a filtered local workspace
   archive. The seed excludes `.git`, gitignored paths, caches, the state dir,
   and sync-excludes. An optional GitHub commit archive is used only when the
   local tree is clean and the exact commit is reachable. Export runs before
   marked host actions and at run end, and preserves the only copy until a
   successful export or explicit abandonment. (Recommended)

B) A Job-local `emptyDir` with a fresh upload or clone for every step.

C) Clone from GitHub and push a branch after every step, using git as the
   inter-step workspace transport.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Per-run ReadWriteOnce PVC seeded from a filtered local workspace archive. The filter is the existing pipeline policy: exclude VCS metadata (`.git` today), gitignored paths via git check-ignore, the declared `caches:` and `sync_excludes:` paths, and the state dir. Cache and sync-exclude paths stay declared in the pipeline because they are toolset-specific; the backend receives the resolved lists and must not invent a second filter list. Import and export may stream internally, but the public prepare and export calls are single lifecycle operations. Export before marked host actions and at run end; preserve the only copy until successful export or explicit abandonment.

### Q-AD5. Kubernetes resource model and labels

The plugin must name and label every resource so the local operator and a
later attempt can find or clean it.

A) One PVC per run or fanout entry, one Job per step, and run, session, entry,
   and role labels on Jobs, pods, PVCs, transfer resources, and NetworkPolicies.
   The namespace is operator supplied. There is no additional control-plane
   workload. (Recommended)

B) One long-lived Job per run that executes all steps.

C) One shared PVC for all entries, with only job-name separation.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. One PVC per run or fanout entry, one Kubernetes Job per step, labels for run, session, entry, and role on every resource, an operator-provided namespace, and no extra control-plane workload.

### Q-AD6. Egress, network, and security boundary

The unit-6 spike used operator egress profiles, a trusted proxy, and per-run
NetworkPolicies. The plugin must reimplement the boundary natively.

A) Operator-supplied egress profiles, a trusted proxy, and per-run
   NetworkPolicies rendered by the plugin. PSA restricted, non-root, dropped
   capabilities, no privilege escalation, and no host paths. (Recommended)

B) Allow all egress and rely on the agent's own controls.

C) Per-pod egress rules without a profile or proxy layer.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Operator-supplied egress profiles, a trusted proxy, and per-run NetworkPolicies rendered by the plugin. PSA restricted, non-root, dropped capabilities, no privilege escalation, and no host paths.

### Q-AD7. Logs, cancellation, orphan recovery, and cleanup

A local operator may be interrupted, and a later attempt must not duplicate or
leak work.

A) Stream each Job's logs live as ordered `LogEvent` values. `cancel` deletes the
   active Job. All resources carry run and session labels; a later attempt can
   re-adopt or reap labelled orphans within a bounded timeout. `close` deletes
   resources only after a successful workspace export or explicit abandonment.
   (Recommended)

B) Collect logs only after completion and leave orphan cleanup to the operator.

C) Delete all resources immediately on any error without attempting export.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Stream live ordered LogEvent values from each Job; cancel deletes the active Job; all resources carry run, session, entry, and role labels; a later attempt re-adopts or reaps matching orphans under a bounded timeout; close removes resources only after a successful export or explicit abandonment. Derived from the approved requirements and prior decisions; not re-asked.

### Q-AD8. Fanout and local view behavior

One backend applies to the whole fanout. The local parent and local viz remain
the operator experience.

A) The local fanout parent opens one session per entry. Each entry gets its own
   run, PVC, Jobs, log stream, retry accounting, and cleanup scope. One entry
   failure does not stop siblings unless the operator cancels. The local view
   model consumes the shared run and fanout state. (Recommended)

B) Mix backends per entry or run.

C) Serve fanout and viz from the cluster in this release.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. One backend for the whole fanout; the local parent opens one session per entry; each entry has independent PVC, Jobs, logs, retries, and cleanup; the local view model remains the operator view. Derived from the approved requirements and prior decisions; not re-asked.

### Q-AD9. Packaging, documentation, and verification

The plugin is consumed by an external operator and must be testable without a
live cloud for most checks.

A) A separate Python package and repository, explicit Fabriek and plugin API
   version support, public installation and configuration docs, conformance,
   fake-client unit tests, kind integration tests, a real AKS smoke with a real
   LLM step, and a two-child private-repo fanout. (Recommended)

B) Keep the plugin inside the Fabriek repository and document it as internal
   only.

C) Ship documentation only; verify manually.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Separate private client-owned distribution; explicit Fabriek and plugin API version support; documentation for install, registration, configuration, run, cancel, and troubleshooting; conformance; fake-client unit tests; kind integration; real AKS smoke with a real LLM; and a two-child private-repo fanout. Derived from the approved requirements and prior decisions; not re-asked.
