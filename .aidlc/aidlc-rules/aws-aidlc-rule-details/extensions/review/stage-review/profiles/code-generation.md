# Code Generation Review Profile

## Focus

- Production wiring: every new module has a non-test caller reachable from the product entry point.
- Old paths removed or deliberately delegated, not left as parallel implementations.
- Tests prove the production path, not a fake that accepts invalid behavior.
- Negative tests for security, containment, cancellation, cleanup, and failure.
- Claims in summaries, changelogs, and plan checkboxes match the evidence.
- The intent ledger matches the shipped behavior.

## Evidence

- the diff and changed files
- the full new production surface, not only the files changed since the previous review round
- tests and test doubles
- runtime output and gate results
- code-generation plan and checkboxes (including the `## Domain contract scope` section for contracted units)
- for contracted units (units subject to the domain-contract requirement; legacy pre-extension units are exempt): `functional-design/domain-contract.json`, the generated `domain-entities.md` and `erd.md` blocks, and the recorded domain-contract review checks
- approved requirements, design artifacts, and intent ledger
- execution plan risk rating

## Mandatory checks

- Review the full new production surface, not only the files changed since the previous review round.
- Every service has a placement justification naming the entity placement tried first and the cohesion violation that forced it; verify each justification against the code and the contract's `entityPlacementAttempt`, `cohesionViolation`, `targetEntities`, and `entryPoints`.
- Check service/entity balance: services do not outnumber entities, and an entity's own behaviour methods are not outnumbered by service methods operating on that entity's data.
- For contracted units, `domain-contract.json` is `status: implemented` once the declared surface resolves, its declared types, public properties, and `{name, arity}` methods match production bidirectionally, its repo-relative file set equals `scope.files` and the plan's `## Domain contract scope` section equals `scope.files`, operations/call surface/entry points/counts resolve against production, and generated blocks in `domain-entities.md` and `erd.md` are fresh. There is no executable domain-contract validator yet: check this from the contract, plan, and production code and record file evidence. Legacy pre-extension units are exempt; a legacy unit that voluntarily added a contract is checked the same way.
- Every new abstraction has a production call site.
- Every replaced path has no remaining production call site or has an explicit delegation.
- Every fake asserts the production request and result types.
- Every security, containment, and data-loss control has a negative test.
- Every plan checkbox has file-level evidence.
- Every release claim cites a test or a probe.
- The ledger delta is empty or approved.

## Blocking findings

- A module used only by tests or other new modules.
- A production entry point still using the old implementation.
- A fake that accepts a request the real system rejects.
- A security control with no negative test.
- A missing cancellation, cleanup, or failure path.
- Service/entity imbalance: services outnumber entities, or an entity's own behaviour methods are outnumbered by service methods operating on that entity's data.
- On a contracted unit: a domain-contract review check missing or unsupported; `domain-contract.json` still `design` when the declared surface resolves; production differing from the declared types, properties, methods, file set, operations, call surface, entry points, or counts; a missing or mismatched `## Domain contract scope` section; stale generated `domain-entities.md` or `erd.md` blocks; or a service justification not supported by the contract and code.
- A summary or changelog claim that the evidence does not prove.
- An intent item silently removed or narrowed.

## Reviewer output

Produce `stage-review-code-generation.md` with a wiring table, a claim-to-evidence table, a negative-test list, and for a contracted unit a domain-contract conformance table covering declared types, properties, methods, files, `status`, the `## Domain contract scope` match, generated block freshness, call surface, entry points, ownership, and service/entity balance, with file evidence.
