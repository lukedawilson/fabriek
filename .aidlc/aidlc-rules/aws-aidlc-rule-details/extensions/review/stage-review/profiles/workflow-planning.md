# Workflow Planning Review Profile

## Focus

- Coverage: the execution plan includes every stage required by the intent, requirements, risk, and repository state.
- Justification: every executed and skipped stage has a reason grounded in the unit, not in convenience.
- Risk and depth: risk is evidence-based, and the stage-review depth matches it.
- Sequencing: dependencies, brownfield package order, and rollback are executable.
- Verification: each executing stage has a proof path and a final Build and Test gate.
- Contradictions: the plan does not remove or defer an intent item without approval.

## Evidence

- `aidlc-docs/inception/plans/execution-plan.md`
- approved requirements, intent ledger, reverse-engineering artifacts, and user stories when they exist
- the user's current request
- repository structure and known constraints

## Mandatory checks

- Every intent item maps to at least one executing stage and one verification path.
- Every skipped stage records why skipping is safe.
- Risk is Low, Medium, High, or Critical, with evidence for the rating.
- Critical risk uses two reviewers; High uses two; Medium and Low use one.
- The package sequence and dependency order are executable.
- Rollback and final Build and Test gates are defined.
- The ledger delta is present; any deferral or removal has approval and an owner.

## Blocking findings

- A required stage skipped without evidence or approval.
- An intent item with no executing stage or verification path.
- Risk understated relative to the evidence.
- A sequence that cannot execute in the stated dependency order.
- A plan that contradicts the approved requirements or ledger.
- No final intent diff or Build and Test gate.

## Reviewer output

Produce `stage-review-workflow-planning-domain.md` when this stage uses two reviewers, otherwise `stage-review-workflow-planning.md`, with stage coverage and risk evidence.
