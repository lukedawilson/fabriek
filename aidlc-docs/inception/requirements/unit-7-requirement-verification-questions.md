# Unit-7 Requirement Verification Questions

Scope note: the direction is fixed by
`aidlc-docs/unit-7-intent-shared-core-pluggable-backends.md`: one shared core,
local Docker only, shared orchestration/run/fanout/view models, and local fanout
and viz. Kubernetes/AKS is deferred to unit 15; the public plugin API is unit 14.
These questions cover only requirements-level gaps that remain after that intent.
They do not re-open the architecture or the extraction rule that a backend must
never own pipeline traversal, routing, retries, verdicts, fanout grouping, or the
view model.

> **Amendment 2026-12-05:** Unit 7 is now a v2 release with no v1 compatibility
> requirement. The Kubernetes adapter and salvage matrix are moved to unit 15.
> V1 run history and loop checkpoints may be ignored and are not migrated. The
> original Q8 and Q9 answers below are retained as history but are superseded by
> FR-7.2 and FR-7.3.

Extension opt-ins: already resolved in `aidlc-docs/aidlc-state.md` under Extension
Configuration. No opt-in questions are repeated here.

## Question 1
What delivery scope should unit 7 record for the intent's six workstreams?

A) Full refactor in this unit: shared orchestration, run/state model, fanout model, and view model; Docker and Kubernetes adapters behind the shared contract; local fanout and viz served from the shared model; Kubernetes execution usable; cloud fanout and cloud serving deferred

B) Foundation slice: shared orchestration, run/state model, Docker adapter, and shared view seam; the Kubernetes adapter is ported behind the contract but is not a supported backend until a later unit

C) Contract and migration design only: define the backend contract, shared models, and migration plan without changing runtime behavior in this unit

D) Other (please describe after [Answer]: tag below)

[Answer]: B minus the Kubernetes part: a pure local refactor that establishes the shared orchestration, run/state model, Docker adapter, fanout model, and shared view seam. No Kubernetes adapter is ported or supported in this unit.

## Question 2
The main branch does not contain the unit-6 cluster package, and the PoC branch will remain unmerged. How should the Kubernetes backend enter unit 7?

A) Selectively port and adapt the reviewed PoC components named in the salvage matrix into main, keeping the PoC branch unmerged and treating it only as reference code

B) Merge the PoC branch history into main, then refactor it into the shared architecture

C) Rebuild the Kubernetes backend from scratch without reusing PoC code

D) Other (please describe after [Answer]: tag below)

[Answer]: N/A. Unit 7 is a local pure refactor and does not port, merge, or rebuild the Kubernetes backend. The unit-6 PoC remains unmerged reference code.

## Question 3
What packaging boundary should the requirements set for this unit?

A) One `fabriek` distribution for now, with dependency direction enforced between shared core and backend modules so they can be extracted into separate packages later

B) Separate packages now, for example a shared core package and distinct Docker and Kubernetes backend packages

C) Keep the current package layout and introduce only the backend interface; defer any dependency-boundary work

D) Other (please describe after [Answer]: tag below)

[Answer]: A) One fabriek distribution, with dependency direction enforced between the shared core and backend modules so extraction remains possible later.

## Question 4
What persistence model should the shared run and fanout state use?

A) One shared canonical model with backend-local durable stores; the local implementation uses SQLite, fanout parent state is persisted and resumable, and each remote backend owns its durable queue

B) One central shared store used by every backend, including remote execution

C) A shared in-memory model only; persistence remains adapter-specific and fanout parent state stays in memory for now

D) Other (please describe after [Answer]: tag below)

[Answer]: D) Other: keep the current local storage model unchanged. SQLite run state and loop checkpoints stay the authoritative local persistence; no distributed store, canonical storage remodelling, or fanout persistence change is required. Local orchestration can return artifacts to the local machine, so backend storage does not need to be distributed.

## Question 5
What execution lifecycle should the shared orchestration rely on?

A) One asynchronous backend contract for every adapter: submit, observe status, cancel, and collect the result, with local Docker running through the same lifecycle as remote execution

B) Synchronous local Docker execution and asynchronous Kubernetes execution, normalized by the shared orchestrator

C) Capability-aware adapters that declare whether they are synchronous or asynchronous, with the orchestrator supporting both modes

D) Other (please describe after [Answer]: tag below)

[Answer]: A) One asynchronous backend contract, with a thin async shim over the existing Docker execution if needed. This must not become a large rewrite of the Docker backend.

## Question 6
How should fanout choose a backend for its entries?

A) A manifest-level default backend with an optional per-entry override, so one fanout may mix local and Kubernetes entries

B) One backend for the whole fanout, selected at launch; no mixed fanout in this unit

C) A single process-wide or environment-selected backend, with no fanout-level or entry-level choice

D) Other (please describe after [Answer]: tag below)

[Answer]: B) One backend for the whole fanout, selected at launch. No mixed-backend fanout in this unit.

## Question 7
What Kubernetes deployment topology should unit 7 support?

A) A deployed Kubernetes execution plane (submission API, workers, and durable run store) while fanout orchestration and viz remain on the local machine

B) A local orchestrator that launches and observes ephemeral Kubernetes jobs directly, with no long-lived cluster control plane

C) Kubernetes is contract-only in this unit; no Kubernetes runtime topology is supported yet

D) Other (please describe after [Answer]: tag below)

[Answer]: D) Other: deferred. No Kubernetes topology is implemented in this unit. Option B remains the future direction and can later be replaced by option A through the same backend seam.

## Question 8
How strict is local-mode compatibility for unit 7?

> **Superseded 2026-12-05:** The approved v2 requirements withdraw the v1
> compatibility guarantee. This answer is retained as historical record only.

A) `pipeline.yaml` format unchanged and existing CLI invocations unchanged; backend selection is additive; current local fanout and viz behavior and appearance preserved

B) `pipeline.yaml` format unchanged, but the CLI may be reorganized as long as the local journey remains available

C) Both the pipeline format and CLI may change where the shared architecture requires it

D) Other (please describe after [Answer]: tag below)

[Answer]: A) Pipeline format, existing CLI invocations, local fanout behavior, and viz appearance are unchanged. Any backend selection is additive and defaults to the existing Docker path.

## Question 9
What should happen to data produced by the current local implementation and by the unit-6 PoC?

> **Superseded 2026-12-05:** The approved v2 boundary allows existing local run
> history and checkpoints to be ignored, not migrated, and not exposed through
> the v2 view. This answer is retained as historical record only.

A) The shared model reads existing local run history and checkpoints; no unit-6 PoC data migration is required because that branch was never deployed and its test data may be discarded

B) Existing local run history remains available through a read-only legacy view; new runs use the shared store; no unit-6 PoC data migration

C) Start fresh: existing local run history and PoC test data may be discarded

D) Other (please describe after [Answer]: tag below)

[Answer]: A) Existing local run history and checkpoints must remain readable in place, with no data migration. Fall back to a fresh start only if a real incompatibility is proven; ask the user before discarding anything.

## Question 10
How should the shared view-model work relate to the current local UI?

A) Preserve the current local fanout page and graph/stage UI experience; refactor their data source onto the shared view model without redesigning them

B) Build the shared view model and use the opportunity to redesign the local fanout and graph/stage UI

C) Define the view-model seam only; keep the current UI implementation untouched in this unit

D) Other (please describe after [Answer]: tag below)

[Answer]: A) Preserve the current local fanout page and graph/stage UI experience; refactor their data source onto the shared view model without redesigning them.

## Question 11
What user and tenancy scope should unit 7 record?

A) Local single-operator use on localhost: no new authentication, remote access, or multi-user tenancy in this unit; the later cloud unit owns those requirements

B) Local multi-user operation with authentication and per-user isolation from this unit

C) Remote or shared access from this unit

D) Other (please describe after [Answer]: tag below)

[Answer]: A) Local single-operator use on localhost, using existing Docker and LLM credentials. No new authentication or remote access. Kubernetes/AKS credential handling is deferred with the Kubernetes backend.

## Question 12
What concurrency requirement should this unit state?

A) No quantified concurrency ceiling; preserve current local behavior and prioritize correctness

B) A specific concurrency target, which you will state in the answer

C) Serialize runs so only one run executes at a time

D) Other (please describe after [Answer]: tag below)

[Answer]: A) No quantified concurrency ceiling; preserve current local behavior and prioritize correctness.

## Question 13
The enabled Resiliency Baseline requires a user decision on its production-oriented rules. Unit 7 has no production deployment, while a later unit owns cloud fanout and serving. How should the requirements apply the baseline?

A) Mark production availability, disaster recovery, backup, multi-zone, formal change management, and incident-response rules N/A for this unit because it is local developer tooling; retain local correctness requirements for cancellation, restart and recovery, bounded retries, timeouts, no state corruption, and version-pinned rollback through the existing release process

B) Treat unit 7 as a production service now and define SLA, RTO/RPO, multi-zone topology, backup, incident response, and formal change management

C) Defer all resiliency requirements to a later unit

D) Other (please describe after [Answer]: tag below)

[Answer]: A) Mark production availability, disaster recovery, backup, multi-zone, formal change management, and incident-response rules N/A for this local developer-tool unit. Retain local cancellation, restart recovery, bounded retries, timeouts, no state corruption, and version-pinned rollback through the existing release process.

## Question 14
What verification obligation should unit 7 carry for the Kubernetes backend?

A) A real AKS smoke run is required in addition to unit and integration tests

B) Kind-based integration tests plus the full automated suite are required; AKS validation is optional

C) Unit tests against a fake backend are sufficient for this unit

D) Other (please describe after [Answer]: tag below)

[Answer]: D) Other: keep the existing local real Docker plus real LLM end-to-end test following the qa-e2e.sh pattern, probably unchanged. No AKS smoke is required because Kubernetes is out of scope.

## Question 15
Should the backend seam be a public extension point in this unit?

A) Internal seam only: keep the contract stable enough for future extraction, but do not promise a third-party plugin API yet

B) Public plugin contract from this unit, including documented discovery and versioning for external backend packages

C) Other (please describe after [Answer]: tag below)

[Answer]: A) Internal seam only: keep the contract stable enough for future extraction, but do not promise a third-party plugin API.
