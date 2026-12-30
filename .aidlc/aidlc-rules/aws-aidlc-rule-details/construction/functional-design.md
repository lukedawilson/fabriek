# Functional Design

## Purpose
**Detailed business logic design per unit**

Functional Design focuses on:
- Detailed business logic and algorithms for the unit
- Domain models with entities and relationships
- Detailed business rules, validation logic, and constraints
- Technology-agnostic design (no infrastructure concerns)

**Note**: This builds upon high-level component design from Application Design (INCEPTION phase)

## Prerequisites
- Units Generation must be complete
- Unit of work artifacts must be available
- Application Design recommended (provides high-level component structure)
- Execution plan must indicate Functional Design stage should execute

## Overview
Design detailed business logic for the unit, technology-agnostic and focused purely on business functions.

## Steps to Execute

### Step 1: Analyze Unit Context
- Read unit definition from `aidlc-docs/inception/application-design/unit-of-work.md`
- Read assigned stories from `aidlc-docs/inception/application-design/unit-of-work-story-map.md`
- Understand unit responsibilities and boundaries

### Step 2: Create Functional Design Plan
- Generate plan with checkboxes [] for functional design
- Focus on business logic, domain models, business rules
- Each step should have a checkbox []

### Step 3: Generate Context-Appropriate Questions
**DIRECTIVE**: Thoroughly analyze the unit definition and functional design artifacts to identify ALL areas where clarification would improve the functional design. Be proactive in asking questions to ensure comprehensive understanding.

**CRITICAL**: Default to asking questions when there is ANY ambiguity or missing detail that could affect functional design quality. It's better to ask too many questions than to make incorrect assumptions.

- ASK questions inline in the chat using the question tool or direct interaction
- Focus on ANY ambiguities, missing information, or areas needing clarification
- Generate questions wherever user input would improve functional design decisions
- **When in doubt, ask the question** - overconfidence leads to poor designs

**Question categories to consider** (evaluate ALL categories):
- **Business Logic Modeling** - Ask about core entities, workflows, data transformations, and business processes
- **Domain Model** - Ask about domain concepts, entity relationships, data structures, and business objects
- **Business Rules** - Ask about decision rules, validation logic, constraints, and business policies
- **Data Flow** - Ask about data inputs, outputs, transformations, and persistence requirements
- **Integration Points** - Ask about external system interactions, APIs, and data exchange
- **Error Handling** - Ask about error scenarios, validation failures, and exception handling
- **Business Scenarios** - Ask about edge cases, alternative flows, and complex business situations
- **Frontend Components** (if applicable) - Ask about UI component structure, user interactions, state management, and form handling

### Step 4: Store Plan
- Save as `aidlc-docs/construction/plans/{unit-name}-functional-design-plan.md`
- Include all [Answer]: tags for user input

### Step 5: Collect Answers and Write Back
- Ask questions inline in chat and collect user responses
- After collecting all answers, write them back to the plan file's [Answer]: tags
- **MANDATORY**: Carefully review ALL responses for vague or ambiguous answers
- **CRITICAL**: Add follow-up questions for ANY unclear responses - do not proceed with ambiguity
- Look for responses like "depends", "maybe", "not sure", "mix of", "somewhere between"
- Create clarification questions file if ANY ambiguities are detected
- **Do not proceed until ALL ambiguities are resolved**

### Step 6: Generate Functional Design Artifacts
- Create `aidlc-docs/construction/{unit-name}/functional-design/business-logic-model.md`
- Create `aidlc-docs/construction/{unit-name}/functional-design/business-rules.md`
- Create `aidlc-docs/construction/{unit-name}/functional-design/domain-entities.md`
- For any unit whose Functional Design begins on or after 2026-12-30 (legacy pre-extension units with existing functional-design artifacts are exempt and not retrofitted; a legacy unit that voluntarily adds a contract is checked the same way), create `aidlc-docs/construction/{unit-name}/functional-design/domain-contract.json` conforming to the domain-contract JSON Schema at `tools/domain-contract.schema.json`
- Create `aidlc-docs/construction/{unit-name}/functional-design/erd.md`; keep deterministic contract-derived blocks fresh: `<!-- domain-contract:entity-inventory:begin/end -->` in `domain-entities.md` (Type, Role, Properties, Methods, File), and `<!-- domain-contract:erd:begin/end -->` (Mermaid `erDiagram`) and `<!-- domain-contract:ownership:begin/end -->` (operation/ownership/justification table) in `erd.md`
- There is no executable domain-contract renderer or validator yet: author the marked blocks deterministically from the contract, check the contract against `tools/domain-contract.schema.json` and its internal consistency rules, and record the check evidence in the stage review artifact; the review also checks declared-versus-production surface, block freshness, stale `Type.Member` and type-section `Member(...)` claims, operation ownership and justifications, entry-point reachability, and service/entity balance
- If unit includes frontend/UI: Create `aidlc-docs/construction/{unit-name}/functional-design/frontend-components.md`
  - Component hierarchy and structure
  - Props and state definitions for each component
  - User interaction flows
  - Form validation rules
  - API integration points (which backend endpoints each component uses)

### 6a. Run the Concurrency/TLA+ gate

Before the Stage Review Gate, run the blocking Concurrency/TLA+ gate defined by `CONC-01` to
`CONC-06` in
`.aidlc/aidlc-rules/aws-aidlc-rule-details/extensions/design/concurrency-tla/concurrency-tla.md`.
Create `aidlc-docs/construction/<unit-name>/concurrency-analysis.md` from
`aidlc-docs/construction/concurrency-analysis-template.md`. Start from the
Application Design `## Concurrency surface` when that stage executed; when it
was skipped, derive the surface from the approved requirements and intent. If the surface is
`present`, ask the user to run TLA+, defer with owner, reason, and follow-up,
or mark it not applicable with a reason. A `none` classification records
`Decision: not applicable` with evidence. If the user chooses to run, invoke
`/verify-fsm --advisory --design` on the Functional Design documents and record
the verdict. A `FINDING` is blocking. An `UNVERIFIED` result is blocking unless
the user accepts the risk with an owner and follow-up. A missing analysis or a
stale analysis after a design change is blocking.

### Stage Review Gate

Before presenting the completion message, run the mandatory stage review defined in `.aidlc/aidlc-rules/aws-aidlc-rule-details/extensions/review/stage-review/stage-review.md` with the matching profile. The gate must be `PASS` or `PASS WITH MINOR`. When it is `CHANGES REQUIRED`, present only Request Changes. Record the review status, artifact path, reviewer, and ledger delta in `aidlc-docs/aidlc-state.md` and `aidlc-docs/audit.md`. For functional design, the review evidence includes the `domain-contract.json` schema and internal consistency check, the generated block freshness check in `domain-entities.md` and `erd.md`, the stale member-reference checks, and the operation ownership/justification/entry-point and service/entity balance checks for every contracted unit; there is no executable domain-contract validator yet, so the reviewer records these checks and their evidence.

### Step 7: Present Completion Message
- Present completion message in this structure:
     1. **Completion Announcement** (mandatory): Always start with this:

```markdown
# 🔧 Functional Design Complete - [unit-name]
```

     2. **AI Summary** (optional): Provide structured bullet-point summary of functional design
        - Format: "Functional design has created [description]:"
        - List key business logic models and entities (bullet points)
        - List business rules and validation logic defined
        - Mention domain model structure and relationships
        - DO NOT include workflow instructions ("please review", "let me know", "proceed to next phase", "before we proceed")
        - Keep factual and content-focused
     3. **Formatted Workflow Message** (mandatory): Always end with this exact format:

```markdown
> **📋 <u>**REVIEW REQUIRED:**</u>**  
> Please examine the functional design artifacts at: `aidlc-docs/construction/[unit-name]/functional-design/`



> **🚀 <u>**WHAT'S NEXT?**</u>**
>
> **You may:**
>
> 🔧 **Request Changes** - Ask for modifications to the functional design based on your review  
> ✅ **Continue to Next Stage** - Approve functional design and proceed to **[next-stage-name]**

---
```

### Step 8: Wait for Explicit Approval
- Do not proceed until the user explicitly approves the functional design
- Approval must be clear and unambiguous
- If user requests changes, update the design and repeat the approval process

### Step 9: Record Approval and Update Progress
- Log approval in audit.md with timestamp
- Record the user's approval response with timestamp
- Mark Functional Design stage complete in aidlc-state.md
