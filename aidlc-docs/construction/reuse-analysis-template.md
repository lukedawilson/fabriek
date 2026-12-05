# Reuse Analysis Template

Use this template for every construction unit's Keep it DRY stage. Copy the
copy-ready front matter and the tables into
`aidlc-docs/construction/unit-<n>/reuse-analysis.md`, then replace every
placeholder.

## Copy-ready front matter

<!-- Copy from here -->
# Reuse Analysis - unit-<n> - <unit-name>

Date: <YYYY-MM-DD>. Stage: CONSTRUCTION / Keep it DRY.

- Unit: unit-<n> - <unit-name>
- Intent: <path to the intent or requirements document>
- Requirements: <path to the approved requirements>
- Functional Design: <path to the approved functional design artifacts, or `N/A - Functional Design skipped`>
- Execution plan: <path to the unit's execution plan>
- Template: `aidlc-docs/construction/reuse-analysis-template.md`
<!-- Copy to here -->

## Instructions

1. **Search the tree, not memory.** Every candidate comes from a real search
   of the repository and carries a `path:line` citation. Record the searches
   in the Search Log.
2. **Every new item needs a justification.** Name the existing candidates
   examined and the specific reason each does not fit. "No existing match" is
   only valid when the Search Log shows the searches that establish it.
3. **Every reuse item names the exact file and flow.** Cite the file and the
   named flow or call site, not just a class name. Required specificity:
   `resolve_docs` (`src/fabriek/engine/loaders.py:142`) with
   `add_document_loader` (`src/fabriek/engine/registry.py:185`) as the flow a
   new document loader reuses, not "reuse the loader registry".
4. **One decision per component.** Allowed decisions are reuse, extend,
   generalize, new, and delete/merge. No blanks, "TBD", or "decide later".
5. **Update the execution plan and, when it executed, the Functional Design.**
   The package sequence names each package's reuse points, or the
   search-backed justification for a `new` package. When Functional Design
   executed, its Files section names the exact files and flows. When it was
   skipped, record `N/A - Functional Design skipped`. Do this before
   presenting the completion message.
6. **A duplicate implementation is Critical.** A second implementation of an
   existing capability blocks the stage until it is resolved by reuse,
   generalization, or delete/merge.
7. **State non-applicability explicitly.** Write `N/A - <reason>` instead of
   omitting a section or leaving a cell empty.

## Capability and Component Inventory

| Capability | Source (intent / requirement / FD) | Existing candidate(s) (file:line) | Decision (reuse / extend / generalize / new / delete/merge) | Exact files / flow | Integration point | Justification for new | Tests / verification |
|------------|------------------------------------|-----------------------------------|------------------------------------------------------------|--------------------|-------------------|-----------------------|----------------------|
| <capability> | <intent, FR/NFR/BR ID, or FD section> | <path:line and the flow it implements> | <reuse / extend / generalize / new / delete/merge> | <exact files and named flow> | <where the unit calls or extends it> | <why the existing candidates do not fit; required for new> | <test file, probe, or check> |
| <capability> | <source> | <path:line> | <decision> | <files and flow> | <integration point> | N/A - <reason> | <verification> |

## Search Log

Record each search so "no existing match" is checkable. Include the command
or the path walked and the result.

| Area searched | Search / command | Candidates found |
|---------------|------------------|------------------|
| <core / frontend / tooling / docs / prior units> | `<git grep -n "..." -- src tests>` | <path:line or "none"> |

## Decision Summary

| Decision | Count | Notes |
|----------|-------|-------|
| Reuse | <n> | <files and flows reused> |
| Extend | <n> | <files extended> |
| Generalize | <n> | <existing call sites and migration> |
| New | <n> | <each new item and its justification reference> |
| Delete/merge | <n> | <removed or folded implementations> |

## Reuse Findings

List every finding with its rule ID and the offending row or statement. When
there are no findings, write `None`.

| Rule | Finding | Resolution |
|------|---------|------------|
| <DRY-01..DRY-04> | <offending row or statement> | <amendment made, or the finding remains open> |

## Duplicate Implementations

List every duplicate capability, the competing implementations, and the
chosen resolution. A remaining duplicate is a Critical finding.

| Capability | Existing implementation (file:line) | Competing implementation (file:line) | Resolution |
|------------|-------------------------------------|--------------------------------------|------------|
| <capability> | <path:line> | <path:line> | <reuse / generalize / delete/merge, with the migration> |

## Plan and Functional Design Updates

- **Execution plan**: `<path>` - package sequence updated with the reuse
  points, or the search-backed justification for a `new` package; packages
  reordered: `<none | list and why>`.
- **Functional Design**: `<path>` - Files section updated with the reuse
  points; design amendments: `<none | list>`. When Functional Design was
  skipped, write `N/A - Functional Design skipped`.
- **Audit**: `<audit entry or path>`.

## Approval

- **Reviewed by**: <name or role>
- **Approved at**: <ISO 8601 timestamp>
- **Audit entry**: <path and timestamp>
