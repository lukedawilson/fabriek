# Keep it DRY

## Purpose
**Make reuse explicit before implementation begins.**

Keep it DRY is the construction stage immediately after Functional Design,
ahead of NFR Requirements when that stage executes and always ahead of Code
Generation. It turns the unit's intent, requirements and, when that stage
executed, functional design into a capability inventory, searches the
repository for what already implements those capabilities, and records a
decision for every component before implementation begins.

When Functional Design executed, it has already proposed components by this
point, so the stage does not assume a blank design. The reuse analysis
confirms, amends, or replaces those proposals, and any change it makes is
written back into the Functional Design artifact. When Functional Design was
skipped, the stage works from the intent and approved requirements and records
the skip.

The stage exists because starting from the new component rather than from the
tree is how a codebase grows a second implementation of a capability it
already has. A written inventory and decision table make reuse checkable at
review time instead of a matter of memory or good intentions.

## Prerequisites
- When Functional Design executes, it must be complete and approved for the
  unit. When the execution plan recorded Functional Design as skipped (a
  simple change with no design work), the stage executes from the approved
  intent and requirements, and the artifact records the skip and its reason.
- The unit's original intent and approved requirements must be available.
  The approved Functional Design artifacts are also required when that stage
  executed.
- The unit's execution plan must be available; the stage updates its package
  sequence.
- The stage is always executed per unit and its review gate is always
  blocking. There is no skip outcome.

## Overview

1. Build a capability inventory from the intent, requirements and functional
   design.
2. Search the tree for every capability.
3. Record one decision per component: reuse, extend, generalize, new, or
   delete/merge.
4. Write the artifact from the template.
5. Update the execution plan, and the Functional Design when that stage
   executed, with the reuse points.
6. Pass the review gate before the next executing construction stage in the
   approved execution plan: NFR Requirements, Infrastructure Design, or Code
   Generation.

## Steps to Execute

### Step 1: Read the source intent and design
- Read the unit's original intent and approved requirements.
- When Functional Design executed, read its approved artifacts:
  - `business-logic-model.md`
  - `business-rules.md`
  - `domain-entities.md`
  - `frontend-components.md` (when the unit has frontend work)
  - `user-journeys.md` (when the User Journeys extension applies)
- When Functional Design was skipped, record the approved skip and use the
  unit intent and approved requirements as the source. Do not require a
  Functional Design artifact or a Functional Design update.
- List every capability the unit adds or changes. A capability is a named
  behaviour or responsibility (for example "load documents for a pipeline",
  "execute a prepared step through the backend contract", or "render run
  history through the shared view model"), not a file or a class.
- Cite each capability's source: the intent, a requirement ID, or an FD
  artifact section.

### Step 2: Search the tree for existing implementations
Search the repository, not memory. A candidate is only recorded when it was
found by a real search and is cited as `path:line`.

Search at least these areas:
- Core and engine: `src/fabriek/core/**`, `src/fabriek/engine/**`,
  `src/fabriek/backends/**`, `src/fabriek/**`.
- Frontend and views: `frontend/**`, `src/fabriek/viz/**`.
- Tests: `tests/**`, `tests/support/**`.
- Tooling and pipelines: `tools/**`, `qa/**`, `fabriek/**`,
  `.github/workflows/**`.
- Documentation and operations: `docs/**`, `planning-docs/**`,
  `aidlc-docs/**`, `spikes/**` (when present).
- Prior decisions and prior units: `aidlc-docs/construction/unit-*/**`,
  `aidlc-docs/inception/**`, `planning-docs/**`, `spikes/**`.

Search by capability name, by the names of the classes and functions the FD
proposes, and by synonyms. Search call sites as well as declarations:
- `git grep -n -E "<capability>|<synonym>" -- src tests frontend tools qa`
- `git grep -n -E "class .*<Name>|def .*<Name>|<method_name>\(" -- src tests frontend`
- `git grep -n -E "<CLI command>|<viz route>|<tool name>" -- src frontend docs`

If `git grep` is unavailable, use `grep -R -n` with the same patterns. Search
untracked files only with `git grep --untracked` or a plain recursive grep.

Record the searches in the template's Search Log so "no existing match" is
checkable.

### Step 3: Record one decision per component
Every component named in the FD or needed by the unit gets exactly one
decision. A component is a class, module, script, frontend component,
command handler, test helper, or infrastructure resource.

- **reuse**: use the existing component unchanged. Name the exact file and
  flow, and the integration point where the unit calls it.
- **extend**: add behaviour to an existing component without changing its
  contract for current callers. Name the file and the extension point.
- **generalize**: move or widen an existing implementation so the existing
  call sites and the new unit share it. Name the current call sites and the
  migration.
- **new**: create a component only when no existing candidate fits. Name the
  candidates examined and the specific mismatch: contract, ownership,
  lifetime, data shape, isolation, build split, or another concrete reason.
  "Nothing exists" is only valid when the Search Log shows the searches that
  establish it.
- **delete/merge**: remove a superseded implementation or fold it into the
  chosen one. Name the call sites and the tests that move.

No component may be left blank or marked "TBD".

### Step 4: Detect duplicate implementations
A second implementation of a capability that already exists is a **Critical**
finding. Duplicates include parallel controllers for the same route family,
copied rendering or validation logic, a second script for an existing tool,
duplicate test helpers, and parallel infrastructure definitions.

Resolve the finding by reuse, generalization, or delete/merge, and record the
resolution in the artifact. A duplicate that remains in the plan blocks the
stage.

### Step 5: Write the artifact
- Copy the copy-ready front matter and tables from
  `aidlc-docs/construction/reuse-analysis-template.md`.
- Save the result as
  `aidlc-docs/construction/unit-<n>/reuse-analysis.md`.
- Fill the Search Log, the capability and component table, the findings, and
  the plan update. Fill the FD update only when Functional Design executed;
  otherwise record `N/A - Functional Design skipped`.
- Do not leave placeholder rows or empty cells. Where a category does not
  apply, write `N/A - <reason>`.

### Step 6: Update the execution plan and, when it executed, the Functional Design
- **Execution plan**: update the package change sequence so every package
  names the existing file or flow it builds on. For a `new` decision, name the
  search-backed justification instead: the candidates examined and why none
  fits. Do not reorder packages unless the reuse analysis changes a
  dependency; when it does, record why.
- **Functional Design** (only when that stage executed): update the Files
  section (or the equivalent artifact section) with the reuse points, exact
  files and flows.
- If Functional Design was skipped, record
  `N/A - Functional Design skipped` in the artifact and do not require a
  Functional Design update.
- If a reuse decision changes a design decision, amend the Functional Design
  artifact when it executed and record the amendment in the artifact and in
  `audit.md`.

### Step 7: Pass the review gate

This review is the Stage Review for the Keep it DRY stage. Do not run a second
stage review. Before dispatching, read
`.aidlc/aidlc-rules/aws-aidlc-rule-details/extensions/review/stage-review/stage-review.md`
and apply its common gate checks:

- The reviewer is a fresh reviewer: a fresh agent with no conversation history.
- The intent ledger is read and every intent row is checked for status,
  approval, and contradiction. Missing or stale ledger is Critical unless the
  unit is a recorded pre-extension unit, in which case record the N/A decision.
- The review artifact includes a `Ledger delta` section.
- Review depth follows the execution plan risk. Critical and High use two
  reviewers with separate domain and adversarial reuse artifacts; both must
  pass. Medium and Low use one reviewer.

A reviewer then checks the inventory against the tree:
- Every capability has a decision.
- Every new item names the candidates examined and the specific reason none
  of them fits.
- Every reuse, extend, generalize, or delete/merge item names the exact file
  and flow.
- Every cited `path:line` resolves and shows the claimed capability.
- No duplicate implementation remains.
- The execution plan's package sequence carries the reuse points, and the FD
  Files section carries them when Functional Design executed. When Functional
  Design was skipped, the artifact records the approved skip and the gate does
  not require an FD update.

The gate fails on any missing decision, unjustified new item, unresolved
duplicate, missing plan update, or missing FD update when Functional Design
executed. List the findings in the artifact under **Reuse Findings**, each
with its rule ID (DRY-01 to DRY-04) and the offending row or statement.

Code Generation cannot start until every component has a decision and every
new item is justified. The stage is always blocking.

### Step 8: Present the completion message
Present the completion message in this structure:

1. **Completion announcement** (mandatory): Always start with this:

```markdown
# Keep it DRY Complete - [unit-name]
```

2. **Factual summary** (mandatory): State what was inventoried and decided.
   Do not include workflow instructions in the summary.

```markdown
Reuse analysis has produced a capability inventory and a recorded decision
for every component:

- [n] capabilities inventoried from the intent, requirements, and functional
  design when it executed
- [n] reuse, [n] extend, [n] generalize, [n] new (each justified), [n] delete/merge
- Duplicate implementations: [none | list]
- Execution plan package sequence updated at [path]
- Functional Design Files section updated at [path], or
  `N/A - Functional Design skipped`
- Reuse Findings: [none | list with rule IDs]
```

3. **Formatted workflow message** (mandatory): Always end with this:

```markdown
> **REVIEW REQUIRED:**
> Please examine the reuse analysis at: `aidlc-docs/construction/[unit-name]/reuse-analysis.md`

> **WHAT'S NEXT?**
>
> **You may:**
>
> **Request Changes** - Ask for modifications to the reuse analysis based on your review
>
> **Continue to Next Stage** - Approve the reuse analysis and proceed to the next executing stage in the unit's execution plan: **NFR Requirements**, **Infrastructure Design**, or **Code Generation**
```

When unresolved findings exist, the message MUST NOT present **Continue to
Next Stage**; only **Request Changes** is available.

### Step 9: Wait for explicit approval and record it
- Do not proceed until the user explicitly approves the reuse analysis.
- Approval must be clear and unambiguous.
- If the user requests changes, update the artifact, the execution plan, and
  the Functional Design when it executed, then repeat the approval process.
- Log the approval in `aidlc-docs/audit.md` with an ISO 8601 timestamp.
- Record the user's approval response in `aidlc-docs/audit.md` with complete
  raw input.
- Mark the Keep it DRY stage complete in `aidlc-docs/aidlc-state.md`.

## Blocking Reuse Finding Behavior
1. Findings are listed in the artifact under the heading **Reuse Findings**,
   each with the rule ID and the offending design statement or row.
2. The completion message MUST NOT present **Continue to Next Stage** while
   unresolved findings exist. Only **Request Changes** is available.
3. Findings are resolved by amending the artifact, the execution plan, or the
   Functional Design when it executed, not by adding justifications in
   chat.
4. Every finding and its resolution is logged in `audit.md`.
5. Where a rule genuinely does not apply, the artifact states
   `N/A - <reason>` rather than omitting the rule.

## Rules

### DRY-01: Inventory from intent
The capability inventory is derived from the unit's original intent, approved
requirements, and approved Functional Design when that stage executed. Every
capability cites its source. The inventory is written before implementation
begins. Components already proposed in Functional Design are not confirmed by
their inclusion there: each one carries a reuse decision, and that decision
may amend the component's design in the Functional Design artifact. When
Functional Design was skipped, there are no FD proposals to confirm and the
inventory is derived from the intent and requirements.

**Verification:**
- Every capability row has a source citation (intent, requirement ID, or FD
  artifact section when Functional Design executed).
- The capability list covers every behaviour and component the FD proposes
  when Functional Design executed.
- Every component proposed in Functional Design carries a decision; none is
  treated as settled by its presence in the FD.
- When Functional Design was skipped, the artifact records the approved skip
  and the inventory cites the intent and requirements.
- No capability is defined by a component name alone.

### DRY-02: Explicit decision for every component
Every component gets exactly one decision: reuse, extend, generalize, new, or
delete/merge. A new component is only accepted with a written justification
that names the existing candidates examined and the specific reason each does
not fit. A reuse, extend, generalize, or delete/merge decision names the exact
file and flow.

**Verification:**
- The decision column has no blanks, "TBD", or "decide later" entries.
- Every new item has a non-empty justification naming the existing candidates.
- Every reuse, extend, generalize, or delete/merge item has a `path:line` and
  a named flow, not just a class name.
- The Search Log records the searches behind every "no existing match".

### DRY-03: Update the execution plan and, when it executed, the Functional Design
The unit's execution plan package sequence carries the reuse points before
the completion message is presented. When Functional Design executed, its
Files section also carries the reuse points. Design changes discovered by the
reuse analysis are amended into the Functional Design when it executed and
recorded in `audit.md`.

**Verification:**
- The execution plan's package sequence names the existing file or flow for
  every package, or the search-backed new-implementation justification for a
  `new` decision.
- The Functional Design Files section names the reuse points and exact files
  when Functional Design executed. When it was skipped, the artifact records
  `N/A - Functional Design skipped`.
- Any design amendment is present in the FD artifact when it executed, and in
  `audit.md`.

### DRY-04: Review gate and duplicates
A reviewer checks the inventory against the tree. Code Generation cannot
start until every component has a decision and every new item is justified.
A duplicate implementation of an existing capability is a **Critical**
finding and blocks the stage until it is resolved by reuse, generalization,
or delete/merge.

**Verification:**
- Each cited `path:line` resolves and shows the claimed capability.
- No duplicate implementation remains in the plan.
- The gate's findings are listed with rule IDs and resolved in the artifact.
- Code Generation has not started before the gate passes.

## Template
Use `aidlc-docs/construction/reuse-analysis-template.md` for the artifact
shape. The template carries the copy-ready front matter, the capability and
component table, the Search Log, the findings section, and the plan and FD
update sections.
