# Unit-7 Tech Stack Decisions

> **Status: NFR REQUIREMENTS DRAFT - AWAITING USER APPROVAL (2026-12-05).**

Stage: CONSTRUCTION - NFR Requirements. Date: 2026-12-05. Sources: the
answers in `aidlc-docs/construction/plans/unit-7-nfr-requirements-plan.md`, the
approved unit-7 requirements, the approved Application Design, and the approved
Functional Design artifacts.

| ID | Decision | Choice | Rationale |
| --- | --- | --- | --- |
| TS-7.1 | Async backend contract | Contract methods are `async def`. The Docker session wraps the existing synchronous sandbox with `asyncio.to_thread`. The CLI and graph keep a synchronous public entry point and use one small `asyncio.run` bridge at the boundary. | Satisfies the one-contract requirement without a large Docker rewrite or a new runtime dependency. Matches NFR-Q1 A. |
| TS-7.2 | Dependency-direction guard | An AST-based pytest test scans imports against an explicit allowed-dependency matrix. Shared-core modules may not import backend packages. Backend-owned orchestration access is rejected by the matrix. | No new dependency; the matrix is reviewable in the test suite. Matches NFR-Q2 A and NFR-7.6. |
| TS-7.3 | V1 data encounter | Ignore v1 run history and loop checkpoints. Print one clear warning naming the checkpoint or run directory and stating that it is not migrated and will not be used. Leave v1 files untouched. | Implements the v2 data boundary without silent data loss or automatic deletion. Matches NFR-Q3 B and FR-7.3. |
| TS-7.4 | Run persistence | Existing SQLite run state and the existing loop-checkpoint shape remain the persisted store for v2-created runs. The shared `Run` is an in-memory aggregate mapped to and from that shape. V1 data is ignored. | Keeps the proven local persistence path, avoids a new database, and follows Q-FD2 A. |
| TS-7.5 | Internal backend registry and seam proof | A code-only internal registry/factory selects a named backend. Docker is the default and only supported production backend. A test-only host-process backend under `tests/support/` is registered through the same factory and runs a minimal real pipeline. No public plugin API. | Proves factory selection without monkeypatching `startup_sandbox`, while keeping unit 7 internal. Matches FR-7.17 and NFR-7.7. |
| TS-7.6 | Performance evidence | Practical targets measured during development and in the real Docker plus real LLM end-to-end run. No CI wall-clock gate. | Follows the unit-5 precedent and avoids flaky timing gates. Matches NFR-Q4 A and NFR-7.5. |
| TS-7.7 | Test tooling | Existing pytest, Docker-marked tests, and Hypothesis. No new test framework or test dependency. | Keeps the current suite and PBT extensions. Matches NFR-7.10 and NFR-7.11. |
| TS-7.8 | Observability | Existing console output, audit JSONL, event output, and viz payloads. The v1 warning is the only new operator-facing message. No new telemetry service or dashboard. | Preserves current observability and keeps the local tool dependency-free. Matches NFR-7.9. |
| TS-7.9 | Packaging and runtime baseline | One `fabriek` distribution. Python >=3.12. No new runtime dependency. Existing pins for pydantic, OpenHands SDK and tools, and other runtime packages remain. | Preserves the current install model and avoids supply-chain churn. Matches NFR-7.10. |
| TS-7.10 | Documentation boundary | Internal AIDLC and architecture docs name the shared-core boundary, dependency direction, v2 data boundary, and deferred unit 14 and unit 15 work. Public docs do not promise a plugin API or Kubernetes backend. | Prevents the internal seam from being mistaken for a published contract. Matches NFR-7.12. |

## Carried-over existing decisions

- Python >=3.12; pydantic for configuration and validation.
- OpenHands SDK and tools pinned at `~=1.17.0` under `COMPAT-SHIMS.md`.
- The viz remains stdlib-only (`ThreadingHTTPServer` and SSE); no web framework.
- Local Docker remains the only supported production backend in unit 7.
- SQLite remains the local run-state store; no distributed or multi-user store is introduced.
- Hypothesis remains the property-based testing framework.

## Deferred

- A public backend plugin API, entry-point discovery, version compatibility, and conformance suite: unit 14.
- A Kubernetes/AKS external backend plugin and cloud orchestration: unit 15.
- A distributed or multi-user run store, remote access, and hosted tenancy.
- A CI performance benchmark with fixed wall-clock thresholds.
