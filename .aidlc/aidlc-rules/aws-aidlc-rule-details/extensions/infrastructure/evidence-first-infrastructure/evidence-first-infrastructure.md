# Evidence-First Infrastructure

## Overview

**MANDATORY cross-cutting constraint on the Infrastructure Design stage of
every construction unit.**

### Flow

This extension is enforced at the Infrastructure Design stage. Because it has
no matching `.opt-in.md` file it is always enforced: load this rule file
immediately at workflow start.

1. Before any infrastructure design work, the evidence survey (EVI-01) runs
   and its results are recorded in the plan file.
2. When the survey does not answer a question the design depends on, the
   spike mandate (EVI-02) applies before design artifacts are generated.
3. Where the repository terraform-provisions Coolify, the Coolify model
   (EVI-03) is loaded at stage start, consulted during the design, and
   machine-checked before the stage completion message.

### Rationale

The yosk-builder project's unit-19 built its network design against Coolify
behavior that was discovered only during late rework: the earlier
`listmonk-internal` destination could not be reached from the builder, and it
had to be retained unreferenced pending removal because deleting it would
fail the apply while coolify-proxy was attached. The same unit's health-check
and command-override decisions each required a round of rework after a probe
against the live system contradicted the design's assumption. Every one of
these rounds was avoidable: the facts were discoverable from in-repo evidence
before the design was written. This extension makes the evidence survey and
the machine-checked Coolify model mandatory so future units stop paying that
rework cost.

### Blocking Infrastructure Evidence Findings Behavior

1. Findings are listed in the infrastructure design artifacts under the
   heading **Infrastructure Evidence Findings**, each with the rule ID and
   the offending design statement or quotation.
2. The stage completion message MUST NOT present **Continue to Next Stage**
   while unresolved findings exist. Only **Request Changes** is available.
3. Findings are resolved by amending the design artifacts or the plan, not
   by chat justifications.
4. Every finding and its resolution is logged in `audit.md`.
5. When a rule genuinely does not apply, the artifacts state
   `N/A - <reason>` rather than omitting the rule.

### Default Enforcement

All rules are blocking by default. Enablement is recorded in
`aidlc-docs/aidlc-state.md` under `## Extension Configuration`.

### Verification Criteria Format

Each rule's Verification section lists the checks a reviewer performs to
confirm compliance. A rule is satisfied only when its checks are demonstrated
in the artifacts, not asserted in chat.

---

## EVI-01: Evidence survey before design

The Infrastructure Design stage opens with an evidence survey. Before the
design plan is written, the agent searches the repository for prior probe
evidence and records what it found.

Search locations:

- `spikes/**` - prior probe results
- `planning-docs/**selection**` - selection decisions and their evidence
- `aidlc-docs/construction/unit-*/infrastructure-design/` - prior units'
  infrastructure designs and their provenance lines
- the repository's terraform sources and their probe comments
- `qa/**` - QA assertions that encode observed behavior
- `RUNBOOKS.md` - operational procedures that record platform behavior

Rules:

- Hard evidence is a replayable artifact: a script, a probe log, a recorded
  command with its output, a comment tied to an observed apply. Prose that
  describes a fact without an artifact is a pointer, not evidence.
- Facts stated in `infrastructure-design.md` carry provenance lines naming
  the artifact that established them.
- The plan file gains an **Evidence survey** section listing what was found,
  where, and which open questions remain.

**Verification:**

- The plan file contains an Evidence survey section.
- Every factual claim in the infrastructure design artifacts that is not a
  design decision carries a provenance line naming a replayable artifact.
- Claims that cannot be tied to an artifact are either removed, restated as
  assumptions, or handed to EVI-02.

---

## EVI-02: Spike mandate for design-critical unanswered questions

When an infrastructure design decision depends on a question the survey did
not answer, or on a claim that contradicts recorded evidence, a spike is
mandatory before the design artifacts are generated.

Rules:

- The spike lives under `spikes/` following `spikes/README.md` conventions.
- The spike runs against the real system. A stateful probe boots the service
  a first time and a second time with a throwaway database, so state carried
  by the first boot cannot mask the second result.
- The spike produces a results document recording the probe commands, their
  output, and the conclusion.
- Facts learned by the spike transfer VERBATIM into the design artifacts.
  The transfer is checked by diffing the design's wording against the
  results document: paraphrases that change the meaning are a finding.
- The plan file gains a **Spike plan** section naming each spike, the
  question it answers, and the design decision that depends on it.

**Verification:**

- Every design decision that depends on an unanswered or contradicted
  question has a corresponding spike with a results document.
- Each spike results document shows two boots for stateful probes.
- The design wording for each transferred fact matches the results document
  on a diff.

---

## EVI-03: Machine-checked Coolify model

When the project terraform-provisions Coolify, the stage loads
`infra/coolify/coolify-model.json` at start and consults it while designing.
The model is the record of what the project has verified about the Coolify
provider and the Coolify server it manages. Projects that do not provision
Coolify through terraform state `N/A - no Coolify terraform in this
repository` in the plan file and are exempt from the rest of this rule.

Rules:

- Load, do not rescan: facts already in the model are cited from the model,
  not re-probed. Staleness is caught by the conformance check and the
  evidence-liveness check below.
- Rerun and update the model when:
  - new probe evidence contradicts a recorded fact, or
  - an EVI-02 spike closes an open fact.
- The plan file gains a **Coolify model delta** section stating which facts
  the design relied on and any additions or changes made to the model.
- Before the completion message, the stage runs
  `python3 tools/check-coolify-model.py`. A failing check is a blocking
  finding.

**Verification:**

- The plan file contains a Coolify model delta section, or the N/A note
  where the repository has no Coolify terraform.
- `python3 tools/check-coolify-model.py` exits 0 in repositories that carry
  the model.
- Every model change made during the stage updates `meta.updated_at` and
  cites the new probe evidence in the changed fact.
