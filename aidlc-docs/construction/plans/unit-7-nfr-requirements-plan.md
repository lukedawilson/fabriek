# Unit-7 NFR Requirements Plan

**Stage**: CONSTRUCTION - NFR Requirements
**Status**: APPROVED (2026-12-05T20:03:40Z). User: "approved"
**Inputs**: approved `aidlc-docs/inception/requirements/unit-7-requirements.md`,
approved `aidlc-docs/inception/application-design/application-design.md`, and
the approved Functional Design artifacts under
`aidlc-docs/construction/unit-7/functional-design/`.

**Stage context**: unit 7 is a local v2 refactor. It adds no runtime service,
listener, credential store, distributed store, or public plugin API. The NFR
work therefore focuses on the async backend contract implementation, the
dependency-direction guard, v1 data encounter behavior, performance evidence,
and the existing security and reliability baselines.

## Execution Checklist

- [x] Read the approved requirements, application design, and Functional Design artifacts
- [x] Confirm the NFR baseline carried in from requirements NFR-7.1 to NFR-7.13
- [x] Resolve NFR-Q1: async backend contract implementation
- [x] Resolve NFR-Q2: dependency-direction guard
- [x] Resolve NFR-Q3: v1 data encounter behavior
- [x] Resolve NFR-Q4: performance evidence
- [x] Generate `nfr-requirements.md`
- [x] Generate `tech-stack-decisions.md`
- [x] Validate the security, resiliency, and PBT baselines
- [x] Present the NFR completion message and await approval

## Questions

### NFR-Q1: Async backend contract implementation

The approved backend contract has one asynchronous, run-scoped session
(prepare, provision, execute, export, cancel, close). The current Docker
sandbox is synchronous, and the requirements forbid a large Docker rewrite and
allow a thin async shim.

A) Define the contract methods as `async def`. The Docker session wraps the
existing synchronous sandbox with `asyncio.to_thread`; the local CLI and graph
keep a synchronous public entry point and use one small `asyncio.run` bridge.
No new runtime dependency. (Recommended)

B) Convert the shared orchestration and local CLI path to async end to end.
No bridge, but a much larger change across graph and stage nodes.

C) Keep the contract synchronous and add a separate async facade only for
future backends. This contradicts the approved one-contract decision.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. The contract methods are async; the Docker session wraps the existing synchronous sandbox with asyncio.to_thread; the local CLI and graph keep a synchronous public entry point with one small asyncio.run bridge; no new runtime dependency.

### NFR-Q2: Dependency-direction guard

FR-7.6 and NFR-7.6 require a test that fails when shared core imports a backend
adapter or when backend code owns orchestration decisions. The repository
already uses pytest.

A) Add an AST-based pytest guard that scans imports against an explicit
allowed-dependency matrix. No new dependency; the matrix and failure messages
are reviewable in the test suite. (Recommended)

B) Add `import-linter` as a development dependency and express the forbidden
imports as a contract configuration.

C) Rely on the existing linter configuration if it can express this boundary,
and add only a small test for backend-owned orchestration access.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Add an AST-based pytest guard that scans imports against an explicit allowed-dependency matrix; no new dependency; the matrix and failure messages are reviewable in the test suite.

### NFR-Q3: V1 data encounter behavior

The approved v2 boundary says v1 run history and checkpoints are ignored, and
v2 never automatically deletes them. What should the operator see when v2
starts in a directory that contains v1 run data?

A) Silently ignore v1 data. V2 starts with fresh v2 state and leaves v1 files
untouched.

B) Ignore v1 data but print one clear warning naming the v1 checkpoint or run
directory, stating that it is not migrated and will not be used. (Recommended)

C) Fail until the operator moves or removes the v1 data.

D) Other (please describe after [Answer]: tag below)

[Answer]: B. Ignore v1 data but print one clear warning naming the v1 checkpoint or run directory, stating that it is not migrated and will not be used.

### NFR-Q4: Performance evidence

NFR-7.5 says the refactor must not add a daemon, broker, network hop, or
distributed store and must not materially slow the local journey. Unit 5 used
practical targets measured during development with no CI performance gate.

A) Keep the unit-5 precedent: practical targets, measured during development
and the real Docker plus real LLM end-to-end run, with no CI wall-clock gate.
(Recommended)

B) Add a dedicated benchmark with explicit time thresholds and a CI gate.

C) Add no performance measurement beyond the existing regression suite.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Keep the unit-5 precedent: practical targets, measured during development and the real Docker plus real LLM end-to-end run, with no CI wall-clock gate.
