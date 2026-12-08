---
description: Run a disciplined root-cause investigation on a bug, incident, or unexpected behaviour. Usage: /root-cause-analysis <symptom | ticket key | log query | case dir>. Use when the user wants an RCA, says "root cause", "investigate", "why did X fail", or hands you a ticket key, log query, or stack trace to debug. No fixes without a stated root cause. No theory without a falsification test.
argument-hint: "<symptom, ticket key, log query, or case dir>"
---

# Root-cause analysis

**Output conventions** - diagram > table > bullets > prose; at most 2 sentences
per block; no bare abbreviations; cut harder when unsure.

Run a disciplined root-cause investigation on a bug, incident, or unexpected
behaviour. **No fixes without a stated root cause. No theory without a
falsification test.**

Distinct from `/postmortem`: this command drives the debugging investigation
itself; `/postmortem` writes up the incident after the fact.

## Input

| Input                                          | Treatment                                                  |
| ---------------------------------------------- | ---------------------------------------------------------- |
| Symptom (`a job stalls at Processing`)         | Investigate this symptom - start from raw logs             |
| Ticket / incident key (story key, issue, `INC-1234`) | Fetch the ticket/incident first, then investigate      |
| Log query / monitoring URL (Kibana, Grafana, log search) | Run the query first; treat returned events as the starting set |
| Existing case dir (`docs/reports/<KEY>/`)      | Resume from its `investigation.md` - pick up at the recorded phase |
| Nothing                                        | Ask the user what to investigate                           |

## Stance

| Principle                       | Practical effect                                                                                              |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| Cause, not signal               | The most visible signal is often downstream of the cause                                                      |
| No fix without root cause       | Symptom patches mask divergence; the next failure recurs                                                      |
| Falsify, don't accumulate       | After a hypothesis feels solid, the next move is to break it - confirming evidence is cheap and biased        |
| Raw before summary              | The most diagnostic line is usually the first to be summarised away                                           |
| Quote verbatim                  | Exception `Message=` and error-handler stack traces carry the cause - never paraphrase                        |
| Observation is not causation    | "X happens" is not "X causes the failure" - separate the two in writing                                       |

## Method - four phases

Create the case directory (`docs/reports/<KEY>/`, see **Case directory**
below) before Phase 1, and update its `investigation.md` at every phase
transition.

```text
Phase 1: Investigate raw evidence
  -> Phase 2: Compare against working analogue
     -> Phase 3: Hypothesise + falsify
        -> falsified? yes: back to Phase 1
        -> falsified? no: Phase 4: Fix at cause
           -> test passes and suite green? no: back to Phase 1
           -> yes: Done; record a retrospective if any earlier theory was wrong
```

### Phase 1 - Investigate

```yaml
goal: Read raw evidence before forming theories.
steps:
  1_read_full_message: Every word of every error message. Do not skim.
  2_reproduce:         Can you cause the symptom on demand? If not, you cannot verify the fix.
  3_recent_changes:    git log + release history on every involved service.
  4_collect_evidence:  stack traces, logs, payloads, state snapshots, timing.
  5_trace_upward:      For every visible error, ask "what called this?" until you reach the original trigger.
log_search:
  id_first: |
    Before searching logs, identify a relevant correlating ID and search from it:
    publish/upload session id, record id, request/trace id, job id, message id.
    A trace/request id is best - it stitches one flow across services with no ambiguity.
    Derive the ID from the reported artifact (the ticket, the screenshot, the failing
    session) - NOT from whatever id happens to appear in the same time window.
  fuzzy_only_as_fallback: |
    Fall back to fuzzy matching (team names, emails, keywords, a time window) ONLY when no
    ID is obtainable. Fuzzy matches have no correlating ID: a busy service emits many
    unrelated flows per second, and a keyword/time hit is NOT proof it belongs to your case.
  confirm_the_id: |
    Before tracing an ID end to end, prove it belongs to the reported case (its
    timestamps / status / subject match the artifact). An id that COMPLETED cleanly cannot explain a
    symptom of "stuck / not done" - that mismatch means you have the wrong id, not the cause.
  ask_for_the_id: |
    If the reported artifact yields no usable ID and fuzzy search can't isolate the case,
    ask the user for one (session id, record id, trace id) rather than guessing further.
required_outputs:
  raw_evidence_block: |
    Verbatim quote of Message= / Exception= for every distinct [ERROR] log line in the
    same job/request/incident. Do not paraphrase. Do not skip "redundant-looking" lines -
    the most diagnostic one is often the easiest to drop.
  error_handler_check: |
    If a stack trace points at an error-handler frame (SetError, ExceptionHandler,
    handle_exception, ...) the cause is in the log line BEFORE the handler fires.
    Find that line explicitly before forming a theory.
```

### Phase 2 - Compare

```yaml
goal: Find a working analogue and diff it against the failing case.
steps:
  1_find_working:        Same code path, different inputs; OR same inputs, prior version.
  2_diff:                Read both ends completely. Don't skim.
  3_identify_difference: What is different about the failing input/state/version?
  4_dependencies:        What does the failing code depend on (external services, env, config, OS)?
```

### Phase 3 - Hypothesise + falsify

```yaml
goal: Form one hypothesis. Test it by trying to break it, not by confirming it.
steps:
  1_one_hypothesis: |
    One clear sentence in cause-class language ("X fails because Y") -
    not symptom-class ("X looks weird").
  2_falsification_test_first: |
    Write the test that would BREAK the theory BEFORE writing up the theory.
    Cheap falsifications:
      - curl the exact URL the failing code is fetching
      - reproduce the input shape in a unit test
      - read the upstream service's docs for the assumption the theory rests on
    If you cannot think of a falsification test, the theory probably isn't testable -
    that is a warning sign, not a green light.
  3_minimal_experiment: Change ONE variable. Predict the outcome before running.
  4_observe:            Did it behave as predicted?
  5_branch:
    survived: Proceed to Phase 4.
    broken:   Back to Phase 1 - what did the falsification reveal?
sentence_check:
  observation_class: "the worker mutates the scheme"
  cause_class:       "the worker mutates the scheme, AND this makes the fetch fail because <evidence>"
  rule: |
    An observation is not a cause. Add "AND this matters because X", then check that you
    have evidence for X. The two clauses carry different epistemic loads.
before_sending_upstream: |
  Re-read the raw evidence one more time. Run grep -Ei "exception|error|fail|timeout" over
  the raw logs. Once a question is sent, another team spends time on your theory -
  pay one more grep first.
```

### Phase 4 - Fix at cause

**Phase 4 approval checkpoint (mandatory).** Phase 4 edits code or tests. If the request
was investigation-only, or did not explicitly ask for a fix or implementation
in this turn, stop after the diagnosis and present it. Do not write or edit
code or tests until the user approves the fix in the current turn. The approval
must be explicit; a request to investigate is not approval to change code.

```yaml
goal: Minimal, root-cause-targeted fix with a test that captures the bug.
steps:
  1_failing_test: Capture the bug behaviour in a failing test first.
  2_minimal_fix:  Fix the cause, not the symptom. Touch as little as possible.
  3_verify:       Failing test passes. Full suite passes. No regressions.
stop_rules:
  fix_failed:              STOP. Re-evaluate the hypothesis. Do not try another patch.
  three_consecutive_fails: STOP and discuss. Architectural issue, not a coding one.
```

## Red flags - stop and reset

| Thought                                       | What to do instead                                          |
| --------------------------------------------- | ----------------------------------------------------------- |
| "Quick fix for now, investigate later"        | Investigate first - quick fixes ossify                      |
| "One more fix attempt" (after several)        | STOP. Hypothesis is wrong. Phase 1.                         |
| "This should work" (no theory of why)         | Form a hypothesis with evidence first                       |
| "Let me just try..."                          | Predict the outcome first; no prediction -> no experiment    |
| "It works on my machine"                      | The difference between machines IS the investigation        |
| "The error-handler is the bug"                | The cause is one frame up - what is the handler hiding?     |

## Known anti-patterns

Distilled from real incident retrospectives.

| Anti-pattern                                              | Countermeasure                                                                            |
| --------------------------------------------------------- | ----------------------------------------------------------------------------------------- |
| Visually striking signal hijacks attention                | After a theory forms, grep `-Ei "exception|error|fail|timeout"` over the raw archive    |
| Summary loses the diagnostic line                         | Quote verbatim `Message=` of every distinct `[ERROR]` line                                |
| Drafting an upstream question cements the wrong theory     | One fresh re-read of raw evidence before sending                                          |
| Falsification skipped                                     | Write the falsification test BEFORE writing up the theory                                 |
| Field-name semantics trusted blindly                      | An external service's field name is not authoritative - check what the field actually records |
| Observation conflated with causation                      | Use cause-class sentences; check the "AND this causes X because Y" clause                 |
| Latching onto an id that's merely in the same time window | Start from an id derived from the reported artifact; confirm its timestamps/status match      |
| Tracing an id that completed to explain a "stuck" symptom | A clean-completion id can't be the cause - wrong id, find the right one before theorising |
| Fuzzy-matching a busy service by keyword/name             | ID-first; fuzzy only when no id exists - a keyword+time hit isn't proof of belonging      |

## Ready-to-close checklist

```yaml
checklist:
  - root cause stated in cause-class language with linking evidence
  - falsification test was written before the writeup of the theory
  - verbatim Message= / Exception= for every distinct [ERROR] line is quoted in the writeup
  - hypothesis was actively challenged (contradicting-evidence grep performed)
  - failing test created; now passes
  - full test suite passes
  - fix is minimal and targets the cause
  - if any earlier theory was wrong, miss is documented in retrospective.md
  - rca.md written in the case directory; investigation.md collapsed into it and deleted
```

## Case directory - persistence and reporting

Every investigation lives in `docs/reports/<KEY>/`, where `<KEY>` is the
ticket or story key if one exists, else `NOTICK-YYYYMMDD` from today's date
(the key names the output directory, not a ticket, so any stable slug works).
`investigation.md` is temporary scaffolding - local only, never committed.
`rca.md` and `retrospective.md` are worth committing; do so on an explicit ask.

```text
docs/reports/<KEY>/
|-- investigation.md    <- working case state; updated at every phase transition
|-- rca.md              <- the deliverable; written at close-out
|-- retrospective.md    <- only if an earlier theory was wrong
`-- evidence/           <- raw log pulls, payloads, screenshots (optional)
```

### investigation.md - working case state

Create it when the investigation starts; update it at every phase transition so
a multi-day or interrupted investigation resumes from the file, not from
conversation memory.

```markdown
# <KEY> - <symptom, one line>
Phase: <1-Investigate | 2-Compare | 3-Hypothesise | 4-Fix>
Correlating id(s): <record / session / trace id - confirmed to belong to the case>

## Evidence so far
<verbatim Message=/Exception= quotes, links to evidence/ files>

## Hypotheses
| # | Hypothesis (cause-class) | Status | Falsification run |
|---|--------------------------|--------|-------------------|

## Next step
<the single next action>
```

On close-out, collapse `investigation.md` into `rca.md` and delete it - the
case file is scaffolding, the report is the artifact.

### rca.md - the deliverable

```markdown
# <KEY> - root cause analysis
## Symptom
## Root cause
<one cause-class sentence - "X fails because Y" - with linking evidence>
## Evidence
<verbatim Message=/Exception= for every distinct [ERROR] line>
## Falsification performed
<the test that tried to break the theory, and its outcome>
## Fix
<change + the failing test that captures the bug, now green>
```

Falsified theories and dead-ends are **stripped** from `rca.md` - they go to
`retrospective.md` (what was believed, why it was wrong, what would have caught
it sooner), and only when a theory was actually wrong.

## Guardrails

- **No fix before a stated root cause** - cause-class language with linking evidence.
- **No summarising exception `Message=`** - quote verbatim, even if it looks redundant.
- **No upstream question without a fresh raw-evidence pass** - grep contradicting signals after the theory feels solid.
- **No single field-name as the only corroborating evidence** - look harder if that's all you have.
- **No log search without a correlating ID** - identify a record / session / trace / request id first; fuzzy-match (names, keywords, time window) only when no id is obtainable, and confirm any id belongs to the reported case before tracing it.
- **Three consecutive failed fixes -> stop and discuss** - architectural issue.
- **Wrong theory along the way -> record the miss** - saves the next investigator.
