# Reverse Engineering Review Profile

## Focus

- Evidence fidelity: every claim about the existing system is traceable to code, configuration, or a recorded command.
- Coverage: components, dependencies, entry points, data stores, external services, and operational assumptions are not silently omitted.
- Staleness: paths, versions, and behavior match the current checkout, not an earlier revision.
- Unknowns: unverified behavior is marked as unknown, not presented as fact.
- Risk: the brownfield findings that could change the design are named, including security and data boundaries.

## Evidence

- `aidlc-docs/inception/reverse-engineering/` artifacts
- the current repository tree and configuration
- the user's current request and intent analysis
- the working tree revision or commit examined

## Mandatory checks

- Every cited path, symbol, version, and dependency resolves in the current tree.
- Every major runtime component and external dependency has a named owner and boundary.
- Behavior claims have a file:line, command output, or probe citation.
- Unverified or inferred behavior is marked unknown and has a follow-up.
- The reverse-engineering artifact records the revision examined.
- The intent ledger does not exist yet at this stage; record `N/A - intent ledger created at Requirements` in the review artifact.

## Blocking findings

- A behavior claim the current code contradicts.
- A major component, trust boundary, or external dependency omitted from the inventory.
- A cited path or symbol that does not resolve.
- An unknown presented as a verified fact.
- A stale artifact that would mislead the next stage.

## Reviewer output

Produce `stage-review-reverse-engineering-domain.md` when this stage uses two reviewers, otherwise `stage-review-reverse-engineering.md`. Include the revision examined and the intent-ledger applicability note.
