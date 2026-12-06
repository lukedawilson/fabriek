# Execution Plan - Unit 14 (Public Backend Plugin API)

> **Status: APPROVED (2026-12-06).** User: "approve and continue" at 2026-12-06T19:00:19Z.
> Unit 14 requirements are approved at `2026-12-06T18:51:56Z`.

## Detailed Analysis Summary

### Transformation Scope (Brownfield)

- **Transformation Type**: New public developer surface over the existing
  internal backend seam. It is additive for external plugin authors while
  preserving the current local Docker default and all unit-7 behavior.
- **Primary Changes**: Add the separate `fabriek-plugin-api` distribution and
  versioned `fabriek.plugin` module; publish the backend contract, lifecycle,
  value types, capability model, error taxonomy, and compatibility policy;
  register backends through the existing pipeline `extensions:` list using an
  explicit `module:Class` ref and a public `add_backend` registry method; add
  `--backend`, `backend list`, and `backend inspect`; make Docker the built-in
  conforming backend; ship a usable local example plugin; ship a self-service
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
- **Structural changes**: Yes. The public package becomes a new distribution;
  the main fabriek package depends on it; the engine registry implements a
  public registration protocol; plugin discovery remains explicit.
- **Data model changes**: No persistence or checkpoint schema change.
- **API changes**: New public Python API, new additive CLI commands and flag,
  and a published compatibility policy. No change to the pipeline schema.
- **NFR impact**: Positive for extensibility. The public contract needs version
  compatibility tests, documentation quality, and conformance coverage. No new
  runtime service or daemon.

### Component Relationships

- **Primary Components**: `fabriek-plugin-api`, public `fabriek.plugin` module,
  public backend protocol and value types, public registry protocol, extension
  registration bridge, CLI backend selection and diagnostics, Docker backend,
  local example plugin, conformance suite.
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
- **Rollback Complexity**: Moderate. The new distribution and additive CLI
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
        WP["Workflow Planning<br/><b>IN PROGRESS</b>"]
        AD["Application Design<br/><b>EXECUTE</b>"]
        UG["Units Generation<br/><b>SKIP</b>"]
        FD["Functional Design<br/><b>EXECUTE</b>"]
        REQ --> US --> WP --> AD --> UG --> FD
    end

    subgraph CONSTRUCTION["CONSTRUCTION PHASE"]
        KID["Keep it DRY<br/><b>EXECUTE</b>"]
        NFR["NFR Requirements<br/><b>EXECUTE</b>"]
        NFRD["NFR Design<br/><b>SKIP</b>"]
        ID["Infrastructure Design<br/><b>SKIP</b>"]
        CG["Code Generation<br/><b>EXECUTE</b>"]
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
| Workflow Planning | In progress | This plan. |
| Application Design | Execute | Define the public package boundary, module layout, component responsibilities, dependency direction, registry protocol, and CLI surface before detailed design. |
| Units Generation | Skip | Unit 14 is one defined unit: the public API and its conformance surface. |
| Functional Design | Execute | Define the public lifecycle, value objects, error taxonomy, capability matrix, registration flow, conformance behavior, and compatibility rules. |
| Keep it DRY | Execute | Required per-unit reuse analysis. Reuse the unit-7 backend contract and existing extension loader rather than introducing a second registration path. |
| NFR Requirements | Execute | Version compatibility tests, documentation sufficiency, packaging, security boundaries, and conformance gates need explicit requirements. |
| NFR Design | Skip | Project precedent: no separate NFR design stage. |
| Infrastructure Design | Skip | No new deployment target or managed infrastructure. Packaging and release configuration belong to Code Generation. |
| Code Generation | Execute | Implement the public package, engine bridge, CLI, Docker conformance, local example plugin, conformance suite, tests, and documentation. |
| Build and Test | Execute | Run the full suite, conformance, packaging, contract tests, docs checks, and release checks. |
| Operations | Placeholder | No operations work in this unit beyond the normal release process. |

## Module Sequence

1. Public package and contract: `fabriek-plugin-api` distribution, versioned
   `fabriek.plugin` module, public value types, lifecycle protocol, capability
   model, error taxonomy, and registry protocol.
2. Engine bridge: make the existing internal registry implement the public
   `add_backend` protocol; expose the minimal engine registry surface through
   the existing extension loading path.
3. Registration: support explicit `module:Class` refs through the pipeline
   `extensions:` list; keep workspace-resident refusal, duplicate-name
   rejection, and unknown-name failure.
4. CLI: add `--backend`, `backend list`, and `backend inspect`; preserve Docker
   as the default and keep one backend per fanout.
5. Docker conformance: make the built-in Docker provider implement the public
   contract and pass the conformance suite without changing its production
   behavior.
6. Local example plugin: a usable host-process backend selected by name,
   documented as trusted local execution without sandboxing.
7. Conformance suite: a self-service pytest suite, not an approval or support
   gate; Fabriek CI runs it against Docker and the example.
8. Contract-compatibility tests: pin the public import surface, value types,
   lifecycle signatures, capability and error taxonomy, version policy, and
   serialization or round-trip behavior.
9. Documentation: public import surface, registration example, lifecycle,
   request/result/error types, capabilities, authentication, cancellation and
   cleanup, packaging, conformance, and a complete AKS-oriented walkthrough.
10. Release: publish the new distribution and main fabriek package with normal
    versioning, changelog, and compatibility checks.

## Success Criteria

- A new plugin can depend only on `fabriek-plugin-api` and register through an
  explicit `module:Class` ref in the pipeline `extensions:` list.
- Docker remains the default and passes the conformance suite.
- `--backend`, `backend list`, and `backend inspect` work with clear
  diagnostics and no change to existing invocations.
- The local example plugin is usable, documented, and selected through the same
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
