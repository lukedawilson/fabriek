# Execution Plan - Unit 14 (Public Backend Plugin API)

> **Status: APPROVED (2026-12-06).** User: "approve and continue" at 2026-12-06T19:00:19Z. Updated by Keep it DRY on 2026-12-06 to remove the separate distribution and record the reuse points.
> Unit 14 requirements are approved at `2026-12-06T18:51:56Z`.

## Detailed Analysis Summary

### Transformation Scope (Brownfield)

- **Transformation Type**: New public developer surface over the existing
  internal backend seam. It is additive for external plugin authors while
  preserving the current local Docker default and all unit-7 behavior.
- **Primary Changes**: Add the stable `fabriek.plugin` module inside the main
  `fabriek` distribution; publish the backend contract, lifecycle,
  value types, capability model, error taxonomy, and compatibility policy;
  register backends through the existing pipeline `extensions:` list using an
  explicit `module:Class` ref and a public `add_backend` registry method; add
  `--backend`, `backend list`, and `backend inspect`; make Docker the built-in
  conforming backend; ship a usable bundled local backend plugin; ship a self-service
  conformance suite; and document the complete public surface so an external
  agent can build an AKS backend from the PyPI page and linked docs.
- **Related Components**: Core backend contract and registry, extension
  loading, engine composition, CLI parsing and diagnostics, Docker backend,
  tests/support host backend, packaging, documentation, and release metadata.
- **Frozen Surfaces**: Docker remains the default backend; existing pipeline
  files and local runs behave unchanged unless `--backend` is supplied; the
  unit-7 lifecycle and run/view semantics remain authoritative; mixed-backend
  fanout stays out of scope; Fabriek's own local CLI and submission API
  authentication remain core-owned; backend authentication remains
  plugin-owned.

### Change Impact Assessment

- **User-facing changes**: Yes for plugin authors and operators who select a
  backend. Existing operators see no change without an explicit selection.
- **Structural changes**: Yes. The public module lives in the main distribution;
  the main fabriek package depends on it; the engine registry implements a
  public registration protocol; plugin discovery remains explicit.
- **Data model changes**: No persistence or checkpoint schema change.
- **API changes**: New public Python API, new additive CLI commands and flag,
  and a published compatibility policy. No change to the pipeline schema.
- **NFR impact**: Positive for extensibility. The public contract needs version
  compatibility tests, documentation quality, and conformance coverage. No new
  runtime service or daemon.

### Component Relationships

- **Primary Components**: public `fabriek.plugin` module,
  public backend protocol and value types, public registry protocol, extension
  registration bridge, CLI backend selection and diagnostics, Docker backend,
  bundled local backend plugin, conformance suite.
- **Shared Components**: Unit-7 core execution boundary, backend registry,
  run lifecycle, orchestration, fanout, view model, configuration loading, and
  existing extension loader.
- **Dependent Components**: Engine composition, CLI, Docker provider, package
  build/release, documentation site, and an external Kubernetes plugin in
  unit 15.
- **Supporting Components**: Contract-compatibility tests, conformance tests,
  import-direction guards, packaging tests, and documentation checks.

### Risk Assessment

- **Risk Level**: High. A public API creates a compatibility obligation and
  exposes lifecycle and error semantics that were previously internal.
- **Rollback Complexity**: Moderate. The public module and additive CLI
  surface can be unpublished or reverted before broad adoption; Docker remains
  the default and no state migration is involved.
- **Testing Complexity**: Complex. The proof needs public import/API tests,
  contract-compatibility tests, conformance tests against Docker and the local
  example, CLI diagnostics tests, packaging tests, and documentation evidence.

## Workflow Visualization

```mermaid
flowchart TD
    Start(["Unit 14 request"])

    subgraph INCEPTION["INCEPTION PHASE"]
        REQ["Requirements<br/><b>APPROVED</b>"]
        US["User Stories<br/><b>SKIP</b>"]
        WP["Workflow Planning<br/><b>APPROVED</b>"]
        AD["Application Design<br/><b>APPROVED</b>"]
        UG["Units Generation<br/><b>SKIP</b>"]
        FD["Functional Design<br/><b>APPROVED</b>"]
        REQ --> US --> WP --> AD --> UG --> FD
    end

    subgraph CONSTRUCTION["CONSTRUCTION PHASE"]
        KID["Keep it DRY<br/><b>COMPLETE - APPROVED</b>"]
        NFR["NFR Requirements<br/><b>COMPLETE - APPROVED</b>"]
        NFRD["NFR Design<br/><b>SKIP</b>"]
        ID["Infrastructure Design<br/><b>SKIP</b>"]
        CG["Code Generation<br/><b>PLAN APPROVED - IMPLEMENTATION HELD</b>"]
        FD --> KID --> NFR --> NFRD --> ID --> CG
    end

    subgraph BUILD["BUILD AND TEST PHASE"]
        BT["Build and Test<br/><b>EXECUTE</b>"]
    end

    CG --> BT
    Start --> REQ
```

Text alternative: requirements are approved; user stories, units generation,
NFR design, and infrastructure design are skipped; Application Design,
Functional Design, Keep it DRY, NFR Requirements, Code Generation, and Build
and Test execute.

## Phases to Execute

| Phase | Status | Rationale |
|---|---|---|
| Requirements Analysis | Complete and approved | All 12 questions answered; public API, registration, lifecycle, capabilities, compatibility, authentication, conformance, documentation, and fanout decisions recorded. |
| User Stories | Skip | This is a public developer API with technical requirements, not an end-user product increment. |
| Workflow Planning | Complete and approved | This plan. |
| Application Design | Complete and approved | Define the public module boundary, module layout, component responsibilities, dependency direction, registry protocol, and CLI surface before detailed design. |
| Units Generation | Skip | Unit 14 is one defined unit: the public API and its conformance surface. |
| Functional Design | Complete and approved | Define the public lifecycle, value objects, error taxonomy, capability matrix, registration flow, conformance behavior, and compatibility rules. |
| Keep it DRY | Complete and approved | Required per-unit reuse analysis. Reuse the unit-7 backend contract and existing extension loader rather than introducing a second registration path. |
| NFR Requirements | Complete and approved | Version compatibility tests, documentation sufficiency, packaging, security boundaries, and conformance gates need explicit requirements. |
| NFR Design | Skip | Project precedent: no separate NFR design stage. |
| Infrastructure Design | Skip | No new deployment target or managed infrastructure. Packaging and release configuration belong to Code Generation. |
| Code Generation | Plan approved for planning - implementation held | Implement the public module, engine bridge, CLI, Docker conformance, bundled local backend plugin, conformance suite, tests, and documentation. The plan is approved, but no code has been written and implementation is held by the user instruction. |
| Build and Test | Execute | Run the full suite, conformance, packaging, contract tests, docs checks, and release checks. |
| Operations | Placeholder | No operations work in this unit beyond the normal release process. |

## Module Sequence

1. Public module and contract: ship `fabriek.plugin` inside the main
   `fabriek` distribution. Generalize the public-safe definitions from
   `src/fabriek/core/backend/contract.py:31,46,74,94,125,144` into
   `src/fabriek/plugin/contract.py`; keep compatibility re-exports in the core
   contract.
2. Engine bridge: extend `src/fabriek/core/backend/registry.py:13`
   `BackendRegistry` with `add_backend` and descriptor metadata; reuse
   `src/fabriek/engine/compose.py:33` `build_backend_registry` and `:57`
   `select_backend`.
3. Registration: extend `src/fabriek/engine/registry.py:185`
   `add_document_loader` and `:245` `load_extensions`; reuse the existing
   workspace-resident import refusal and add the public import audit. Do not
   add a second loader.
4. CLI: extend `src/fabriek/engine/cli.py` with `--backend`, `backend list`,
   and `backend inspect`; reuse the compose selection function and keep Docker
   as the default.
5. Docker conformance: extend `src/fabriek/backends/docker/provider.py:38`
   `DockerBackendProvider` and `src/fabriek/backends/docker/session.py`
   `DockerBackendSession` to implement the public protocols and log stream.
6. Bundled local backend plugin: generalize `tests/support/host_backend.py`
   into `src/fabriek/plugins/local/`; register it through the normal extension
   path, and let tests use the bundled plugin or a thin test wrapper.
7. Conformance seam: add `src/fabriek/plugin/conformance.py` with
   `run_conformance(provider)`. Reuse the shared lifecycle contracts; do not
   add a separate conformance package or CLI.
8. Contract tests: extend `tests/test_core_backend_contract.py`,
   `tests/test_core_backend_registry.py`, `tests/test_engine_composition.py`,
   and `tests/test_unit7_pbt.py` with public import, signature, value,
   version, and PBT checks.
9. Documentation: add `docs/plugin-api.md`; reuse the existing docs nav,
   PyPI README, and GitHub Pages site; include the bundled local plugin
   walkthrough and the AKS-oriented walkthrough.
10. Release: publish the main `fabriek` package only; there is no separate
    plugin-api distribution. Update the changelog and compatibility checks.

## Success Criteria

- A new plugin can depend on `fabriek` but import only `fabriek.plugin` and
  register through an explicit `module:Class` ref in the pipeline `extensions:`
  list.
- Docker remains the default and passes the conformance suite.
- `--backend`, `backend list`, and `backend inspect` work with clear
  diagnostics and no change to existing invocations.
- The bundled local backend plugin is usable, documented, and selected through the same
  real registry path.
- Contract-compatibility tests fail if the public import surface, value types,
  lifecycle signatures, capabilities, errors, or version policy break.
- The PyPI page and linked docs are sufficient for an external agent to build,
  package, register, test, and select an AKS backend without reading Fabriek
  source.
- Plugin-owned authentication is documented; Fabriek passes no cloud
  credentials or control-plane token.
- Full tests, conformance, packaging, ASCII, and documentation checks pass.

## Approval

This plan requires explicit Workflow Planning approval before Application
Design starts. On approval, record the exact user response in
`aidlc-docs/audit.md`, update `aidlc-docs/aidlc-state.md`, and begin
Application Design for unit 14.
