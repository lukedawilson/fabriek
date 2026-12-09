---
description: Extract a concurrency FSM from source code or design Markdown and verify it with TLA+/TLC for deadlocks, TOCTOU, and safety violations. Usage: /verify-fsm <source-file-or-design.md>... [output-dir] [--advisory] [--design]
argument-hint: "<source-file-or-design.md>... [output-dir] [--advisory] [--design]"
agent: builder
---

You are the TLA+ FSM verifier. Run the extraction, modelling, and TLC
verification in this session. Do not commit the generated `.fsm/` artifacts.

## Argument parsing

Parse `$ARGUMENTS`.

- `--advisory` enables advisory review mode.
- `--design` marks the inputs as design documents. Use it when the FSM is
extracted from Functional Design Markdown instead of implementation source.
- A token ending in `.py`, `.ts`, `.js`, `.go`, `.cs`, `.java`, `.rs`, or
  `.md` is a source file. With `--design`, a `.md` token is a design document.
- A remaining non-option token that is not a source file is the output
  directory. Accept a bare relative directory such as `models`; do not require
  a slash. If several non-source tokens remain, treat the last whitespace-free
  token as the output directory and the earlier tokens as protocol description
  text.
- No source files: ask the user with the `question` tool which files contain
  the concurrent code. Stop until answered.

Verify every source or design file exists. If one is missing, stop and name it.

Advisory mode has no user questions. Interactive mode may ask the questions
below.

## Output directory

If an output directory was passed, use it. Otherwise derive a slug from the
current branch:

```bash
git rev-parse --abbrev-ref HEAD
```

Strip a leading `GSL-NNNNN-` or `loop/fanout/` prefix. Replace every character
outside `[A-Za-z0-9._-]` with `-`. Default to `fsm` if the result is empty.
The output directory is `.fsm/<slug>/fsm` relative to the repository root.

In advisory mode the output directory is always `.fsm/<slug>/fsm`; ignore any
caller-supplied directory.

Interactive mode may use a caller-supplied directory outside `.fsm/`, but the
command must then write a `.gitignore` in that directory that names the exact
generated files. Do not use a broad `*.md` ignore; it would hide unrelated
documentation.

`git rev-parse --show-toplevel` gives the working directory.

## Safety property

Interactive mode: ask the user with the `question` tool:

> In one or two sentences, what safety property must this protocol guarantee?
> For example: "No VideoReady event is broadcast for a period that has already
> been deleted." If you do not know, describe the state names and locks and I
> will derive it.

Advisory mode: derive the property from any protocol description in the
caller's prompt, otherwise from the state names, guards, and lock usage in the
source or design. Do not ask.

The invariant must be a state predicate. It must not use temporal operators.

## Step 1 - Read the source or design and extract the FSM

Read every input file in full. With `--design`, read the design documents as
the authority: use state names, guards, invariants, actor descriptions, lock or
lease rules, and Mermaid diagrams. Do not expect implementation code, and cite
the heading or diagram where each extracted fact appears. Without `--design`,
read source files as implementation code.

Identify:

- shared locks: mutexes, semaphores, named locks, distributed lock keys, leases;
- state machines: status enums, state variables, guard conditions;
- critical sections: what runs while each lock is held, and in what order;
- actors: threads, goroutines, async methods, background workers, message
  handlers, supervisors;
- check-then-act sequences that can become TOCTOU races;
- terminal conditions: what stops each actor, what happens at end of life.

Produce a Mermaid `stateDiagram-v2` with:

- the outer lock lifecycle, for example Idle to ActorAHeld to Idle;
- each actor's sub-states inside its critical section;
- unguarded paths with no lock;
- terminal states.

Interactive mode: present the diagram and ask the user to confirm it with the
`question` tool. Apply corrections and re-present until confirmed.

Advisory mode: include the diagram in the final verdict without a confirmation
gate.

## Step 2 - Write the TLA+ model

Create the output directory. Write four files.

### Module skeleton

```tla
--------------------------- MODULE <ModuleName> ---------------------------
EXTENDS Naturals, TLC

CONSTANTS LockIdle, LockActorA, LockActorB
CONSTANTS <actor and domain constants>

VARIABLES lock, aState, bState, <domain variables>
vars == << lock, aState, bState, <domain variables> >>

TypeOK == ...

Init == ...

ActorA_Acquire == ...
ActorA_Release == ...
ActorB_Acquire == ...
ActorB_Release == ...

Next == \/ ActorA_Acquire \/ ActorA_Release
        \/ ActorB_Acquire \/ ActorB_Release
        \/ <domain actions>

Spec == Init /\ [][Next]_vars

Terminal == <the valid terminal state predicate>
NoDeadlock == Terminal \/ ENABLED Next
SafetyInvariant == <the state predicate from the safety property>
LockConsistency == <lock and critical-section consistency>
=============================================================================
```

Rules:

- One atomic TLA+ action per actor action.
- Lock acquisition and release happen atomically with the first and last state
  transition inside each critical section.
- Variables that can only change under a lock must be guarded by that lock in
  their action preconditions.
- Use `Init /\ [][Next]_vars` only. Do not add `WF_vars(Next)`; this is a
  safety-only model and weak fairness conflicts with terminal states.
- The core safety invariant must be a state predicate so TLC can evaluate it
  per state.
- `CHECK_DEADLOCK FALSE` suppresses TLC deadlock reporting. To retain deadlock
  coverage, define `Terminal` from the valid end states and
  `NoDeadlock == Terminal \/ ENABLED Next`, and include `NoDeadlock` in the
  invariants. Every nonterminal state must have an enabled next action.

### Configuration

```cfg
CHECK_DEADLOCK FALSE

SPECIFICATION Spec

CONSTANTS
    LockIdle = "Idle"
    ...

INVARIANTS
    TypeOK
    NoDeadlock
    SafetyInvariant
    LockConsistency
```

`CHECK_DEADLOCK FALSE` is required because terminal states are valid end
states. `NoDeadlock` is the actual deadlock check: an unintended blocked state
violates it even though TLC itself does not report a deadlock.

### Companion Markdown

Write `<ModuleName>.md` explaining the variables, invariants, and the safety
argument in plain English. Include a variables table, an invariants section,
and a scenario-coverage table.

### Output ignore file

Write `<output-dir>/.gitignore`:

```
<ModuleName>.tla
<ModuleName>.cfg
<ModuleName>.md
verification-report.md
*.out
*.tlc
states/
```

Name the generated files exactly. Do not use a broad `*.md` pattern; it would
hide unrelated documentation when the output directory is not dedicated.

## Step 3 - Find or install TLC

Resolve the jar in this order and stop at the first match:

```bash
resolve_tlc() {
  if [ -n "${TLC_JAR:-}" ] && [ -f "$TLC_JAR" ]; then
    printf '%s\n' "$TLC_JAR"
    return 0
  fi
  for root in "$HOME/.vscode/extensions" /Applications "$HOME/Library"; do
    found=$(find "$root" -name tla2tools.jar 2>/dev/null | head -1)
    if [ -n "$found" ]; then
      printf '%s\n' "$found"
      return 0
    fi
  done
  found=$(command -v tla2tools.jar 2>/dev/null || true)
  if [ -n "$found" ]; then
    printf '%s\n' "$found"
    return 0
  fi
  return 1
}
TLC_JAR=$(resolve_tlc)
```

If none is found, download the latest release to `/tmp/tla2tools.jar`:

```bash
curl -L -o /tmp/tla2tools.jar \
  https://github.com/tlaplus/tlaplus/releases/latest/download/tla2tools.jar
```

Export the path as `TLC_JAR` for the next step.

## Step 4 - Run TLC

Run from the output directory:

```bash
cd <output-dir> && java -cp "$TLC_JAR" -XX:+UseParallelGC \
  tlc2.TLC <ModuleName>.tla \
  -tool -modelcheck \
  -config <ModuleName>.cfg \
  -workers auto \
  2>&1 | tee /tmp/tlc-run.out
```

Read the output:

| Output | Meaning |
| --- | --- |
| `Model checking completed. No error has been found.` | Clean pass |
| `Error: ...` | Invariant violation or parse error |
| `Deadlock reached` | The config was not applied, or the spec has an unintended deadlock |
| `N distinct states found` | Coverage. Very low counts suggest over-restrictive guards |

## Step 5 - Analyse the result

Clean pass: report the distinct state count, the invariants checked, and one
plain-English paragraph on what was formally verified. Leave the artifacts in
the gitignored output directory. Do not commit them and do not cite the path
from source, tests, ADRs, or public docs. If an invariant is worth keeping,
state it in the relevant ADR and name the test that guards it.

Parse or type error: in interactive mode, diagnose the message, fix the `.tla`
file, and rerun TLC. In advisory mode, return `VERDICT: UNVERIFIED` with the
parse or type error; do not repair or rerun.

`NoDeadlock` violation: treat it as an unintended deadlock. Read the
yielded state, identify which actors are blocked, and classify the root cause
as a protocol bug or a missing terminal state. In interactive mode, propose a
fix and rerun after approval. In advisory mode, return
`VERDICT: FINDING (blocking)`.

TLC reports `Deadlock reached` despite `CHECK_DEADLOCK FALSE`: verify the
`.cfg` on disk contains `CHECK_DEADLOCK FALSE`. If it does, write the override
to `<ModuleName>.cfg.override` and rerun with that config. This is a TLC or
config application problem, not the protocol deadlock check.

Invariant violation: read the counterexample trace and identify the violated
invariant, the action sequence, and the variable values at the violation.
Classify the root cause:

- spec bug: the model does not encode the protocol correctly;
- code bug: the model encodes what the code does, but the code is wrong.

Interactive mode: present the analysis and proposed fix with the `question`
tool. Do not edit source without an explicit yes. A non-structural source fix
can be applied and TLC rerun. A structural source fix requires re-extraction.
If the user says no, ask whether to revise the fix, accept the behaviour and
document why, adjust the invariant, or stop.

Advisory mode: do not fix anything. Return `VERDICT: FINDING (blocking)` with
the invariant, the counterexample, the root-cause classification, and the
candidate fix location.

## Advisory verdict

Advisory mode runs extraction, TLA+, and TLC exactly once. Do not pause for
confirmation. Do not edit source or design files. Return one of:

```text
VERDICT: PASS
States explored: <N>
Invariants checked: <list>
Extracted FSM:
<mermaid stateDiagram-v2 block>
Summary: <one plain-English line>
```

```text
VERDICT: FINDING (blocking)
Invariant violated: <name>
Counterexample: <plain-English action sequence>
Root cause: <spec bug | code bug - explain why>
Candidate fix location: <file:approx-line or .tla guard>
Extracted FSM:
<mermaid stateDiagram-v2 block>
```

```text
VERDICT: UNVERIFIED
Reason: <java missing | tla2tools.jar unavailable | parse/type error | TLC failed or incomplete>
```

## Final report

When the session ends, write `<output-dir>/verification-report.md`:

```markdown
# FSM Verification Report

**Protocol:** <protocol description>
**Source files:** <files>
**Date:** <today>

## Result: PASS | FAIL | STOPPED

## States explored: <N>
## Invariants checked: <list>

## Findings

<For each violation: invariant, counterexample, root cause, resolution>

## What was formally verified

<Plain-English statement of the safety guarantee TLC confirmed>
```

Interactive mode: stop when TLC reports no errors and the user confirms, or
when the user asks to stop. Advisory mode: write the report, return the
verdict, and stop immediately; do not ask for confirmation. Do not commit
`.fsm/` artifacts or any generated model/report files.
