# AI-DLC State Tracking

## Project Information
- **Project Type**: Brownfield
- **Start Date**: 2026-10-17T10:58:41Z
- **Current Stage**: INCEPTION - unit 16 meta-loop Requirements Analysis approved at 2026-12-07T17:48:05Z; Q1-Q11 answered; ubiquitous language fixes `fanout` as a step type in `pipeline.yaml`; requirements at `aidlc-docs/inception/requirements/unit-16-requirements.md`; Workflow Planning approved at 2026-12-07T18:28:25Z; Application Design in progress; application design plan at `aidlc-docs/inception/plans/unit-16-application-design-plan.md` with Q-AD1 through Q-AD7 pending; execution plan at `aidlc-docs/inception/plans/unit-16-execution-plan.md`; design acceptance criterion requires one path with the old in-repo and cross-repo fanout orchestrator modules removed, not adapted. Unit 15 Kubernetes/AKS external plugin Requirements approved at 2026-12-07T15:29:59Z and amended 2026-12-07 for pre-host-action export; prerequisite plan `planning-docs/091-pre-host-action-backend-export.md` is merged as ddb4a30; Workflow Planning approved at 2026-12-07T17:37:58Z; Application Design approved at 2026-12-07T18:29:11Z; Functional Design approved at 2026-12-07T18:58:34Z; Keep it DRY approved at 2026-12-07T21:05:35Z; NFR Requirements approved at 2026-12-07T21:19:41Z; Infrastructure Design approved at 2026-12-07T21:47:11Z; Code Generation Part 1 approved; Part 2 plan amended and approved 2026-12-10, delegated to the fabriek dev loop (NFR artifacts under aidlc-docs/construction/unit-15/nfr-requirements/; Q-FD1-Q-FD6 answered A; functional design under aidlc-docs/construction/unit-15/functional-design/); question file at `aidlc-docs/inception/requirements/unit-15-requirement-verification-questions.md`; Q1-Q13 answered. Unit 14 public backend plugin API is COMPLETE and released in 2.0.0rc2 (PR #27 merged at 30def36; release commit d8129b6). Unit 15 uses the fanout-unit-6 PoC as a design spike only; no code is lifted from it. Infrastructure Design plan at `aidlc-docs/construction/plans/unit-15-infrastructure-design-plan.md`; EVI-01 survey recorded; Q-INFRA1 answered A (kind with Calico and a spike); Q-INFRA2 answered A (AKS 1.36 with Azure Network Policy Manager plus kind 1.36); Q-INFRA3 answered A (operator-supplied digest-pinned images with overridable defaults); EVI-02 spike resolved (kind with Calico; evidence at aidlc-docs/construction/unit-15/infrastructure-design/spike-s-15-01.md); infrastructure design artifacts approved at 2026-12-07T21:47:11Z. No implementation has started inline. Design amended 2026-12-09: the run identity is the checkpoint thread ID from `BackendOpenRequest.run_id`; `run_scope` and the local lock are removed; the concurrency model is folded into the unit-15 Functional Design and code-generation plan; TLA+ PASS 183 states generated, 102 distinct, depth 28. Temporary plugin staging is plugins/fabriek-kubernetes/; the final deliverable remains a separate private distribution.

## Workspace State
- **Existing Code**: Yes
- **Reverse Engineering Needed**: Yes
- **Workspace Root**: /Users/luke/dev/work/dev-tooling/fabriek (repo moved from /Users/luke/dev/work/agent-engine; reverse-engineering artifacts predate the move and are stale for path references)

## Code Location Rules
- **Application Code**: Workspace root (NEVER in aidlc-docs/)
- **Documentation**: aidlc-docs/ only
- **Structure patterns**: See code-generation.md Critical Rules

## Intent
- **Primary Intent**: Guardrails and sandboxing for the fabriek pipeline library, in two stages:
  1. SDK-level hardening - harden the existing tooling injection via what the OpenHands SDK provides
  2. Kernel-level sandboxing - kernel-enforced sandboxing for guardrails (namespaces/cgroups/seccomp via Docker)

## Execution Plan Summary
- **Total Stages**: 12 phase gates (Inception 7, Construction 6, Operations placeholder)
- **Stages to Execute**: Application Design, Functional Design, NFR Requirements, Code Generation, Build and Test
- **Stages to Skip**: User Stories (internal refactor), Units Generation (unit 7 is already one defined unit), NFR Design (project precedent: no perf/HA work), Infrastructure Design (no new infrastructure or deployment target)
- **Unit Order**: Unit 1 output-passing fix + file-tool removal -> Unit 2 SDK hardening -> Unit 3 kernel-level sandboxing (vertical slices) -> Unit 4 Claude Dynamic Workflows driver (withdrawn) -> Unit 5 workspace egress isolation (complete) -> Unit 6 AKS proof of concept (complete 2026-12-05; branch only, never deployed) -> Unit 7 local shared core + internally pluggable Docker backend seam (requirements, Workflow Planning, and Application Design approved; Functional Design approved; NFR Requirements approved; Code Generation Part 1 approved; Part 2 generation delegated to the fabriek dev loop; local fanout and viz) -> Unit 14 public backend plugin API (COMPLETE and released in 2.0.0rc2; PR #27 merged at 30def36; release d8129b6) -> Unit 15 Kubernetes/AKS external plugin (Requirements approved at 2026-12-07T15:29:59Z and amended 2026-12-07; prerequisite plan 091 merged at ddb4a30; Workflow Planning approved at 2026-12-07T17:37:58Z; Application Design approved at 2026-12-07T18:29:11Z; Functional Design approved at 2026-12-07T18:58:34Z; Keep it DRY approved at 2026-12-07T21:05:35Z; NFR Requirements approved at 2026-12-07T21:19:41Z; Infrastructure Design approved at 2026-12-07T21:47:11Z; Code Generation Part 1 approved; Part 2 plan amended and approved 2026-12-10, delegated to the fabriek dev loop; local operator, per-run ReadWriteOnce PVC, one Kubernetes Job per step, native egress, engine-owned retries, cancellation/orphan recovery, end-of-run and pre-commit export; no construction started; design amended 2026-12-09: the run identity is the checkpoint thread ID from `BackendOpenRequest.run_id`, the run Lease key is `(cluster_id, namespace, run_id)`, `run_scope` and the local lock are removed; the concurrency model is folded into the unit-15 Functional Design and code-generation plan; TLA+ PASS 183 states generated, 102 distinct, depth 28)

## Extension Configuration
- **Domain Standards**: Yes - enabled (Requirements Analysis, 2026-10-17)
- **Resiliency Baseline**: Yes (scoped) - enabled as directional guidance, desktop-tool scope (retries/recovery in; server load/HA/DR out) (Requirements Analysis, 2026-10-17)
- **Security Baseline**: Yes - enabled (Requirements Analysis, 2026-10-17)
- **Property-Based Testing**: Yes (Partial) - pure functions + serialization round-trips only (Requirements Analysis, 2026-10-17)
- **External Surfaces Validation**: Yes - enabled (rule set from the unit-10 postmortem, 2026-11-06; applies whenever the design depends on an SDK, external API, or auth flow)
- **Evidence-First Infrastructure**: Yes - enabled (all rules blocking; EVI-03 applies when the repository terraform-provisions Coolify, N/A otherwise; effective from the next Infrastructure Design stage; 2026-11-30)
- **Concurrency/TLA+ Gate**: Yes - enabled as a blocking workflow extension (2026-12-09). Application Design records the concurrency surface. Functional Design creates `concurrency-analysis.md`, asks for an explicit run, defer, or not-applicable decision, and invokes `/verify-fsm --advisory --design` when chosen. A FINDING blocks approval; UNVERIFIED blocks unless the user accepts the risk with an owner and follow-up. No silent skip.
- **Stage Review Gate**: Yes - enabled as a blocking workflow extension (2026-12-08). Every executing stage is preceded by an independent stage-profile review. High risk uses two reviewers, Medium and Low use one. Maximum two review rounds per stage. The intent ledger at `aidlc-docs/inception/requirements/<unit>-intent-ledger.md`, or `aidlc-docs/inception/requirements/intent-ledger.md` for a project-scoped workflow, is required and checked at every gate.

## Workflow Extension: Keep it DRY
- **Keep it DRY (2026-12-06, user directive)**: the core AI-DLC workflow now inserts a Keep it DRY reuse-analysis stage immediately after Functional Design and before NFR Requirements and Code Generation (`construction/reuse-analysis.md`, rules DRY-01..DRY-04). Every unit gets `aidlc-docs/construction/unit-<n>/reuse-analysis.md` from `aidlc-docs/construction/reuse-analysis-template.md`, with a recorded reuse, extend, generalize, new, or delete/merge decision for every component and a blocking review before NFR Requirements and Code Generation. This applies to new units from 2026-12-06 onward; existing units keep their approved stage paths and are not retrofitted.

## Workflow Extension: Concurrency/TLA+ Gate
- **Concurrency/TLA+ Gate (2026-12-09, user directive)**: Application Design records a mandatory `## Concurrency surface` section in `application-design.md` with actors, shared state, coordination, check-then-act paths, external resource lifecycles, a `none` or `present` classification, and evidence. Functional Design creates `aidlc-docs/construction/<unit>/concurrency-analysis.md` from `aidlc-docs/construction/concurrency-analysis-template.md`, asks the user to run TLA+, defer with owner/reason/follow-up, or mark it not applicable with a reason, and invokes `/verify-fsm --advisory --design` when run is chosen. A FINDING blocks approval; UNVERIFIED blocks unless the user explicitly accepts the risk with an owner and follow-up. The stage review profiles check the surface, analysis, decision, verdict, and stale-analysis risk. This is a gate inside the stages, not a new stage. It applies to new units from 2026-12-09 onward; pre-extension units record `N/A - Concurrency/TLA+ Gate not applicable (pre-extension unit)`.

## Workflow Extension: Stage Review Gate
- **Stage Review Gate (2026-12-08, user directive)**: every executing AI-DLC stage now runs an independent, stage-profile review before its user approval gate. The rule is `.aidlc/aidlc-rules/aws-aidlc-rule-details/extensions/review/stage-review/stage-review.md`; profiles cover Reverse Engineering, Requirements Analysis, User Stories, Workflow Planning, Application Design, Units Generation, Functional Design, NFR Requirements, NFR Design, Infrastructure Design, Code Generation, and Build and Test. Critical and High risk use a domain reviewer and an adversarial reviewer with separate artifacts; Medium and Low use one reviewer. Critical and Important findings block the gate. Maximum two review rounds per stage. The intent ledger at `aidlc-docs/inception/requirements/<unit>-intent-ledger.md`, or `aidlc-docs/inception/requirements/intent-ledger.md` for a project-scoped workflow, is created with Requirements and checked at every stage for preserved, extended, deferred-approved, or removed-approved intent; silent removal or narrowing is Critical. The final Build and Test gate requires a resolved intent diff. Keep it DRY reuse review satisfies the gate for its stage only when it performs the common gate checks. This applies to new units from 2026-12-08 onward. A pre-extension unit recorded as not retrofitted records `N/A - Stage Review Gate not applicable (pre-extension unit)` and is not blocked; no intent ledger is invented for it.

### INCEPTION PHASE (unit-7 entry, 2026-12-05)

- [x] Requirements Analysis - approved 2026-12-05T16:40:20Z; amended 2026-12-05 for a v2 release (v1 zero-breaking-change constraint withdrawn; FR-7.2 and NFR-7.13 replaced)
- [ ] User Stories - SKIP (internal architecture refactor; single operator; no new user-facing behavior)
- [x] Workflow Planning - approved 2026-12-05T16:44:06Z (execution plan at `aidlc-docs/inception/plans/execution-plan.md`; unit-6 plan archived as `execution-plan-unit-6-archived.md`; stages: Application Design EXECUTE, Units Generation SKIP, Functional Design EXECUTE, NFR Requirements EXECUTE, NFR Design SKIP, Infrastructure Design SKIP, Code Generation and Build and Test EXECUTE)
- [x] Application Design - approved 2026-12-05T18:49:06Z (plan and answers at `aidlc-docs/inception/plans/application-design-plan.md`; artifacts generated under `application-design/`; prior unit-1-3 artifacts archived under `application-design/archive/unit-1-3/`)
- [x] Functional Design - approved 2026-12-05T19:27:25Z (plan at `aidlc-docs/construction/plans/unit-7-functional-design-plan.md`; Domain Exposition complete; artifacts under `construction/unit-7/functional-design/`)
- [x] NFR Requirements - approved 2026-12-05T20:03:40Z (plan at `aidlc-docs/construction/plans/unit-7-nfr-requirements-plan.md`; `nfr-requirements.md` and `tech-stack-decisions.md` generated)
- [ ] Units Generation - SKIP (unit 7 is already one defined unit of work; implementation slices belong in the code-generation plan)
- [x] Code Generation - PART 1 APPROVED 2026-12-05T20:05:02Z (plan at `aidlc-docs/construction/plans/unit-7-code-generation-plan.md`)
- [x] Code Generation - PART 2 implemented at 0940331 (2026-12-06); review remediation plan 086 items 3, 2, 1, and 5 complete; local and Docker suites green; the real Docker plus LLM end-to-end test remains pending.

---

###  INCEPTION PHASE (unit-6 re-entry, 2026-11-30)

- [x] Workspace Detection - 2026-11-30T15:44:29Z (resumed; unit 6 retargeted per planning-docs/068; unit 7 superseded)
- [x] Requirements Analysis - 2026-11-30 (unit-6 verification questions Q1-Q6 answered inline: scope A, ceiling D, worker failure A, auth A, images A, local compat A; requirements recorded in aidlc-docs/inception/requirements/unit-6-requirements.md; APPROVED by the user 2026-11-30)
- [ ] User Stories - proposed SKIP (internal tooling; consistent with the original 2026-10-17 decision)
- [x] Workflow Planning - approved 2026-11-30 (execution plan at aidlc-docs/inception/plans/execution-plan.md; unit-10 plan archived as execution-plan-unit-10-archived.md; stages: FD EXECUTE with EXTSRF probes first, NFR Requirements EXECUTE, NFR Design SKIP, Infrastructure Design EXECUTE, Code Generation + Build and Test EXECUTE)
- [x] Licensing Decision - RESOLVED 2026-11-30: B (AGPLv3 + commercial dual licensing; one codebase, build unchanged; LICENSE becomes AGPL-3.0 with unit 6 construction; later open-core split remains available). Recorded in FR-6.11.
- [x] Licensing Decision (supersession) - 2026-12-13: Apache-2.0 core with a broad-grant CLA (`planning-docs/098`). Supersedes the AGPL-3.0 answer recorded above.

---

## Stage Progress
- [x] Workspace Detection - 2026-10-17T10:58:41Z
- [x] Reverse Engineering - completed 2026-10-17T10:58:41Z; artifacts at aidlc-docs/inception/reverse-engineering/
- [x] Requirements Analysis - approved by user 2026-10-17T12:15:00Z (directives: Unit 1 = findings/verdict-passing mechanism first; skip User Stories; units = vertical slices)
- [ ] User Stories - SKIPPED (user confirmed; internal tooling)
- [x] Workflow Planning - approved 2026-10-17T12:25:00Z (user restated 3 units: output-passing fix + file-tool removal, SDK hardening, kernel isolation)
- [x] Application Design - approved 2026-10-17T13:20:00Z (DDD amendments applied; domain diagrams approved)
- [x] Units Generation - approved 2026-10-17 (numeric unit names unit-1/2/3; story-map maps FR/NFR IDs; artifacts in aidlc-docs/inception/application-design/)
- [ ] NFR Design - SKIP (no perf/HA; infra in Infrastructure Design)

###  CONSTRUCTION PHASE

Per-unit construction stages (6 stages per unit for new units from 2026-12-06: Functional Design, Keep it DRY, NFR Requirements, NFR Design, Infrastructure Design, Code Generation; Build and Test is the global final step).

- Unit 1: output-passing fix + file-tool removal - Functional Design [x]
- Unit 1: output-passing fix + file-tool removal - NFR Requirements [x]
- Unit 1: output-passing fix + file-tool removal - NFR Design [x] (global SKIP)
- Unit 1: output-passing fix + file-tool removal - Infrastructure Design [x]
- Unit 1: output-passing fix + file-tool removal - Code Generation [x]
- Unit 2: SDK hardening - Functional Design [x]
- Unit 2: SDK hardening - NFR Requirements [x]
- Unit 2: SDK hardening - NFR Design [x] (global SKIP)
- Unit 2: SDK hardening - Infrastructure Design [x]
- Unit 2: SDK hardening - Code Generation [x]
- Unit 3: kernel-level sandboxing (always-on) - Functional Design [x]
- Unit 3: kernel-level sandboxing (always-on) - NFR Requirements [x]
- Unit 3: kernel-level sandboxing (always-on) - NFR Design [x] (global SKIP)
- Unit 3: kernel-level sandboxing (always-on) - Infrastructure Design [x]
- Unit 3: kernel-level sandboxing (always-on) - Code Generation [x]
- Unit 4: Claude Dynamic Workflows driver - WONTSHIP/WONTDO (withdrawn 2026-10-22; excluded from construction progress)
- Unit 5: workspace egress isolation - Functional Design [x] (approved 2026-10-25)
- Unit 5: workspace egress isolation - NFR Requirements [x] (approved 2026-10-25)
- Unit 5: workspace egress isolation - NFR Design [x] (global SKIP)
- Unit 5: workspace egress isolation - Infrastructure Design [x] (approved 2026-10-25)
- Unit 5: workspace egress isolation - Code Generation [x] (complete 2026-10-25, dogfood loop build f9231ba)
- Unit 9: viz redesign - Functional Design [x] (approved 2026-11-04)
- Unit 9: viz redesign - NFR Requirements - NOT RUN (execution plan approved as 3 stages: Functional Design, Code Generation, Build and Test; NFR-9.1..9.5 folded into Functional Design)
- Unit 9: viz redesign - NFR Design [x] (global SKIP)
- Unit 9: viz redesign - Infrastructure Design - NOT RUN (same 3-stage plan; viz is a Python-embedded page, no infra work)
- Unit 9: viz redesign - Code Generation [x] (complete 2026-11-04, user-driven implementation, browser-verified)
- Unit 10: multi-provider runtime - WONTSHIP/WONTDO (withdrawn 2026-11-06; code reverted by the user, superseded by the planning-docs/058 Copilot-as-endpoint direction; excluded from construction progress)
- Build and Test: green at unit-3 close (2026-10-21, full suite incl. docker-marked tests); re-run at unit-5 close (2026-10-25): 80 unit-5 tests green locally, 244-test regression sweep green, docker-marked integration tests green on CI Linux; re-run at unit-9 close (2026-11-04): 1292 passed, 1 skipped (full suite incl. test_repo_ascii.py); browser-verified (desktop + mobile emulation, theme toggle, fail-edge amber lighting, thread-id copy feedback)

## Unit Progress

### unit-1 (output-passing fix + file-tool removal) - COMPLETE
- [x] Functional Design - approved 2026-10-17T14:35:00Z
- [x] NFR Requirements - approved 2026-10-17T15:00:00Z
- [x] Infrastructure Design - approved 2026-10-17 (all categories N/A)
- [x] Code Generation - approved 2026-10-18 (user: "Seems to work. Commit and push, mark unit complete")
- [x] Build and Test - full suite green: 373 passed (mechanical `test` command substance)

### unit-2 (SDK hardening) - COMPLETE
Scope FR-1.1 (tool-surface semantics - `tools:` as sole capability allowlist; no `filter_tools_regex`), FR-1.4 (task_tracker instruction removed), FR-1.5 (command-step shell hardening), FR-1.6 (action-step subprocess hardening), FR-1.7 (extension tool-registration validation)
- [x] Functional Design - approved 2026-10-18 (FD-1 drop task_tracker instruction; FD-2 capabilities + FinishTool + ThinkTool; FD-2b drop regex; FD-3 hybrid shell; FD-4 any-registered-name collision; FD-5 deeper subprocess hardening)
- [x] NFR Requirements - approved 2026-10-18 (NFR-1=C hybrid env; refined: LLM key included by default; `env_allowlist` optional key)
- [x] Infrastructure Design - approved 2026-10-18 (all 7 categories N/A; container infra deferred to unit-3)
- [x] Code Generation - complete 2026-10-19 (dev loop self-hosted: `proc.py` + registry/actions/stages/config/agents hardening + `env_allowlist` + tests)
- [x] Build and Test - full suite green: 391 passed (mechanical `test` command substance)

### unit-3 (kernel-level sandboxing, always-on) - COMPLETE (2026-10-21)
Scope FR-2.1-FR-2.6 (always-on sandbox; Docker backend on ALL platforms - native bwrap/Landlock path dropped 2026-10-19, Sandbox surface retained as extension seam; fail-fast when no runtime; host-side commit; agent git-mutation blocking; per-step env + setup provision phase)

- [x] Functional Design - approved 2026-10-19 (FD-1 conservative default profile; FD-3c git-mutation block; FD-4 always-on directive; FD-5 interface-level fakes; artifacts in aidlc-docs/construction/unit-3/functional-design/ - amended in place during NFR stage)
- [x] NFR Requirements - approved 2026-10-19 (NFR-1 per-step env; NFR-2 persistent-per-run; NFR-3 docker CLI; NFR-5 setup hook provision phase + stamp caching; NFR-6 CI ubuntu+windows; major directive: drop native backend, keep interface; artifacts in aidlc-docs/construction/unit-3/nfr-requirements/)
- [x] Infrastructure Design - approved 2026-10-19 (ID-1 own dev image via CI/GHCR; ID-2 any compliant daemon, API >=1.43, Linux-containers mode on Windows; ID-3 ~/.fabriek/state, one stamp/key; ID-4 caps 4g/2cpu exec, 8g/4cpu provision, per-pipeline override; ID-5 JSONL audit + 5MB rotation; ID-6 GitHub-hosted ubuntu+windows CI; ID-7 repo-shipped docs/setup.md user guide; ID-8 terminology = kernel-level sandboxing; artifacts in aidlc-docs/construction/unit-3/infrastructure-design/ + construction/shared-infrastructure.md)
- [x] Code Generation - complete (implemented by the dev loop: isolation.py + Docker sandbox + per-step env/setup + SDK terminal seam; releases v0.3.0 -> v1.0.0a5; plan-014 per-stage networking `network: true` added post-FD)
- [x] Build and Test - full suite green incl. docker-marked integration tests (host daemon); validated end-to-end in the consumer repo unit-8 run (user: "tested it thoroughly in the consumer repo repo and it's working")
- [ ] Operations (placeholder)

### unit-4 (Claude Dynamic Workflows driver) - WONTSHIP/WONTDO (2026-10-22)

Withdrawn by user directive 2026-10-22 ("Let's rip it out and mark unit 4 as wontship/wontdo"). Rationale: the Claude Workflow tool's no-filesystem/no-shell sandbox makes the adapter agent-mediated at every seam (command gates, viz events, prompts) - not worth the divergence from engine-mode guarantees. NO Claude adapter ships (not even viz-only). The core/engine/viz module split IS KEPT (independent value: dependency contracts, guard tests, light installs). Adapter-surface removal = planning-docs/017-remove-unit-4-adapter.md -> release 1.0.0a7 (renumbered 2026-10-22; setup-stamp/venv hardening split out to planning-docs/016-sandbox-venv-hardening.md). Historical docs (requirements FR-4.x, unit-4 construction artifacts, intent doc) remain as history.

### unit-5 (workspace egress isolation) - COMPLETE (2026-10-25)

- Intent document: aidlc-docs/unit-5-intent-workspace-egress-isolation.md (drafted 2026-10-23; extended 2026-10-24 with live-sourced findings from plan 023 browser hardening; amended 2026-10-25 with the FD proxy-resolution note)
- Scope: per-step mount granularity (rw / ro / absent) + egress allowlists + .git blindness; closes plan 023 follow-up 5 (read-only workspace, the residual write/exfil channel after the browser sandbox engages) and supersedes the narrow plan 023 Phase B
- Functional Design: plans/unit-5-functional-design-plan.md (Q1-Q9, F1, F2, D-1, D-2); artifacts in aidlc-docs/construction/unit-5/functional-design/ (business-logic-model.md, business-rules.md BR-1..12, domain-entities.md, step-execution-flow.md)
- NFR Requirements: plans/unit-5-nfr-requirements-plan.md (NFR-1..6; NFR-2/NFR-6 superseded 2026-10-25 by user directive: engine-managed per-policy egress proxy on ALL platforms, no nftables, no privileged CI); artifacts in aidlc-docs/construction/unit-5/nfr-requirements/ (nfr-requirements.md NFR-5.1..5.8, tech-stack-decisions.md TS-1..8)
- Infrastructure Design: plans/unit-5-infrastructure-design-plan.md (ID-1..6); artifacts in aidlc-docs/construction/unit-5/infrastructure-design/ (infrastructure-design.md, deployment-architecture.md; shared-infrastructure.md N/A justified)
- Code Generation: plans/unit-5-code-generation-plan.md (Part 1 APPROVED 2026-10-25, user: "Ok, approved, continue"; 15 TDD steps incl. the folded-in ERD-review step 15: run_agent onto Runtime); implemented by the dogfood loop - commits f9231ba "feat: construct unit unit-5 (agent dev loop)", a1dee63 "release: v1.0.0a17", 2e7ea1f "docs(planning): add 027 artifact-injection plan; QA probe-plan rules"; tooling paths (pipeline.yaml mounts/egress declarations, README unit-5 docs, version pins) committed by the human as 77f8c86
- Build and Test: 80 unit-5 tests green locally; 244-test regression sweep green; docker-marked integration tests green on CI Linux; QA verdict PASS (run 6cb529022644 - QA probes found and got fixed a real defect: malformed egress targets now fail load with value-naming messages)
- Post-QA hardening (2026-10-25): fail-closed-on-proxy-death test added and implemented (EgressProxy.is_alive + AE-SBX-018 in _run_profile; BR-11.3 - no networked execution runs without egress enforcement)
- Next: Unit 6 (now complete as an AKS proof of concept; see the unit-6 section below) - deferred amendments still open (requirements.md / unit-of-work.md opt-in wording, story-map rows for units 5-7)

### unit-6 (AKS proof of concept) - COMPLETE AND SUCCESSFUL (2026-12-05)

- Status: COMPLETE AND SUCCESSFUL AS AN AKS PROOF OF CONCEPT. NOT a production release. The implementation is on `loop/fanout/unit-6` (PR #3) and will not be deployed or merged.
- What was proved: real AKS control-plane apply, submission API and worker execution, Kubernetes-backed sandbox steps, real model calls, private repository clone and branch push, tenant secrets, egress profiles, and an authenticated central run browser.
- What was not proved: cloud fanout, a deployed version of the local live graph and stage UI, a shared orchestration model, multi-tenancy, or any production service claim.
- Closeout record: `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md`.
- Historical design intent: the unit was retargeted on 2026-11-30 from a simple cloud deployment to the cloud-native direction in planning-docs/068. The construction docs are retained as proof-of-concept history and carry a PoC status banner.

### unit-7 (shared core with a local backend seam) - FUNCTIONAL DESIGN APPROVED (2026-12-05T19:27:25Z)

- Intent document: `aidlc-docs/unit-7-intent-shared-core-pluggable-backends.md`.
- Direction: one shared local product core, with Docker as the only supported production backend. Backend selection is an internally pluggable named registry and factory: another Fabriek-shipped backend can be added by implementing the internal contract and registering it, without editing orchestration. A test-only host-process backend proves factory selection. The contract is shaped so a public plugin API and external Kubernetes/AKS plugin can be added later without moving orchestration into them.
- Scope for this unit: a v2 release with no v1 compatibility guarantee. Preserve the local fanout and viz experience, the local single-operator model, safety boundaries, and the existing SQLite/checkpoint shape for v2-created runs. V1 run history and checkpoints are not migrated. No Kubernetes/AKS adapter, distributed store, persisted fanout, auth, tenancy, public plugin API, or external package discovery.
- Requirements: `aidlc-docs/inception/requirements/unit-7-requirements.md` (approved 2026-12-05T16:40:20Z) and `unit-7-requirement-verification-questions.md` (answered).
- Workflow Planning: `aidlc-docs/inception/plans/execution-plan.md` (approved 2026-12-05T16:44:06Z).
- Application Design: approved 2026-12-05T18:49:06Z. Plan and recorded answers at `aidlc-docs/inception/plans/application-design-plan.md`. Artifacts under `aidlc-docs/inception/application-design/`: `components.md`, `component-methods.md`, `services.md`, `component-dependency.md`, `application-design.md`. Prior unit-1-3 artifacts archived under `aidlc-docs/inception/application-design/archive/unit-1-3/`.
- Supersedes the earlier unit-7 Linux-native intent, which is archived at `aidlc-docs/unit-7-intent-linux-native-sandboxing.md`.
- Functional Design: approved 2026-12-05T19:27:25Z. Plan at `aidlc-docs/construction/plans/unit-7-functional-design-plan.md`; Q-FD1 through Q-FD6 answered; artifacts at `aidlc-docs/construction/unit-7/functional-design/`. Part 2 code is committed at 0940331; review remediation plan 086 is in progress.

### unit-14 (public backend plugin API) - INTENT (2026-12-05)

- Intent document: `aidlc-docs/unit-14-intent-public-plugin-api.md`.
- Direction: turn the unit-7 internal backend extension point into a supported public contract for separately installed backend packages. The public surface covers versioned request, result, capability, error, cancellation, and cleanup types; package entry-point discovery; compatibility and deprecation policy; public documentation and a conformance suite; and an explicit trust model for external code that receives workspaces, credentials, and execution authority.
- Scope for this unit: backend plugins only. Docker remains built in and the default. No marketplace, auto-install or auto-update service, untrusted plugin sandbox, or public extension points for loaders, actions, agents, or LLM providers.
- Unit 15 is the first external consumer and must not require Kubernetes code in fabriek core.
- Unit 14 is COMPLETE and released in 2.0.0rc2; PR #27 merged at 30def36; release commit d8129b6.

### unit-15 (Kubernetes/AKS external plugin and cloud orchestration) - CODE GENERATION PART 2 APPROVED

- Intent document: `aidlc-docs/unit-15-intent-kubernetes-aks-backend.md`.
- Direction: deliver the Kubernetes/AKS backend as an external plugin distribution that implements the unit-14 public contract. The plugin begins with topology B: a local operator process uses the operator's AKS credentials through the CLI or Kubernetes API to launch and observe ephemeral cluster execution resources. No long-lived Kubernetes control plane is required in the first version.
- Topology A remains a later replacement through the same contract: a deployed execution plane with submission API, durable queue, workers, and remote run store, only if topology B proves insufficient.
- Scope for this unit: one backend per fanout, local fanout parent and local viz remain the operator experience, and local storage remains authoritative. Cloud fanout, cloud-served viz, mixed local/cloud fanout, multi-tenancy, and hosting are deferred. Kubernetes code, manifests, and client dependencies live in the plugin distribution, not in fabriek core.
- Stage Review Gate: N/A - Stage Review Gate not applicable (pre-extension unit). The gate applies to new units from 2026-12-08 onward; unit-15 predates it and is not blocked.
- The full unit-6 proof-of-concept Keep/Adapt/Retire reuse matrix moved here from the unit-7 intent.
- The user directed on 2026-12-07 that no code is copied from the PoC. `fanout-unit-6` is a design spike only: it informs the design and highlights solved problems and failure modes.
- Requirements approved at 2026-12-07T15:29:59Z. Question file: `aidlc-docs/inception/requirements/unit-15-requirement-verification-questions.md` (created 2026-12-07; Q1-Q13 answered). Requirements document: `aidlc-docs/inception/requirements/unit-15-requirements.md` (approved at 2026-12-07T15:29:59Z). Q1 answered A: local orchestration, one Kubernetes Job per step, Fabriek runs locally with locally stored AKS credentials and observes the Jobs; the operator machine must have cluster access. Q2 answered A: a per-run ReadWriteOnce PVC is seeded from the local prepared workspace, excluding `.git`, gitignored paths, caches, the state dir, and sync-excludes, with an optional GitHub archive download when the local tree is clean and the exact commit is reachable. `export` writes changed files back to the local workspace before marked host actions and at run end; `close` deletes the claim only after a successful export or explicit abandonment. Q3 answered A: `backend_config` supplies a kubeconfig path or content plus optional context and namespace; the plugin loads it with the Kubernetes client and fails loudly on missing or invalid credentials. Q4 answered A: reimplement operator egress profiles and the trusted proxy boundary with native Kubernetes NetworkPolicies, keeping the mandatory ordered log stream; the spike is a design reference only. Q5 answered A: Kubernetes Job retries are zero; the shared Fabriek engine owns all retries, attempt accounting, verdicts, and routing. Q6 answered A: one session per run; `cancel` deletes the active Job or pod; all resources are labelled with run and session identity; the plugin re-adopts or cleans up matching orphans on the next attempt. Q7 answered A: export the full run workspace as one archive at run end and before a marked host-side action such as `commit`, not after every step; multiple calls are idempotent; a failed or absent export preserves the only workspace copy; the local mirror uses the shared sync-back declared-rw paths and excludes. Q8 answered A: stream Kubernetes pod logs live, convert them into ordered `LogEvent` values, and retain the final log for the run. Q9 answered A: the local parent launches independent child sessions through the plugin; each fanout entry has its own run, BackendSession, PVC, labelled Jobs, log stream, retry accounting, and cleanup scope; one entry failure does not stop siblings unless the operator cancels. Q10 answered A: label all Jobs, pods, PVCs, NetworkPolicies and transfer resources with run and session identity; close deletes them and a later attempt reaps labelled orphans with a bounded timeout. Q11 answered A: fake-client unit tests, kind integration, real AKS smoke with an LLM step, and a two-child private-repo fanout are release evidence; adapt the existing `/qa-regression` command for local checks and use kind for local Kubernetes QA; minikube is not needed. Q12 answered A: a separate Python distribution that depends on `fabriek` for `fabriek.plugin`, carries its own Kubernetes client and manifests, registers through explicit `module:Class` in `extensions:`, and declares its supported Fabriek and plugin API versions. Q13 answered A: topology B only, local operator, local fanout parent, local viz, local run store authoritative, single operator; no cloud fanout, cloud viz, hosted service, multi-tenancy, or topology A. Requirements approved at 2026-12-07T15:29:59Z. Prerequisite plan `planning-docs/091-pre-host-action-backend-export.md` is merged as ddb4a30 and the pre-host-action export hook is present. Unit-15 requirements were amended on 2026-12-07 to permit export before marked host actions and to preserve the workspace until successful export or explicit abandonment. Workflow Planning approved at 2026-12-07T17:37:58Z; Application Design approved at 2026-12-07T18:29:11Z; Functional Design approved at 2026-12-07T18:58:34Z; Keep it DRY approved at 2026-12-07T21:05:35Z; NFR Requirements approved at 2026-12-07T21:19:41Z; Infrastructure Design approved at 2026-12-07T21:47:11Z; Code Generation Part 1 approved; Part 2 plan amended and approved 2026-12-10, delegated to the fabriek dev loop (NFR artifacts under aidlc-docs/construction/unit-15/nfr-requirements/; Q-FD1-Q-FD6 answered A; functional design under aidlc-docs/construction/unit-15/functional-design/). The execution plan is APPROVED. The unit-14 execution plan was archived as `aidlc-docs/inception/plans/execution-plan-unit-14-archived.md`. Infrastructure Design is approved at 2026-12-07T21:47:11Z; plan at `aidlc-docs/construction/plans/unit-15-infrastructure-design-plan.md`; EVI-01 survey recorded; Q-INFRA1 answered A (kind with Calico and a spike); Q-INFRA2 answered A (AKS 1.36 with Azure Network Policy Manager plus kind 1.36); Q-INFRA3 answered A (operator-supplied digest-pinned images with overridable defaults); EVI-02 spike resolved (kind with Calico; evidence at aidlc-docs/construction/unit-15/infrastructure-design/spike-s-15-01.md); infrastructure design artifacts approved at 2026-12-07T21:47:11Z. No implementation has started inline. Design amended 2026-12-09: the run identity is the checkpoint thread ID from `BackendOpenRequest.run_id`; `run_scope` and the local lock are removed; the concurrency model is folded into the unit-15 Functional Design and code-generation plan; TLA+ PASS 183 states generated, 102 distinct, depth 28. Temporary plugin staging is plugins/fabriek-kubernetes/; the final deliverable remains a separate private distribution.

### unit-16 (meta-loop for in-repo and cross-repo fanout) - REQUIREMENTS APPROVED (2026-12-07)

- Intent document: `aidlc-docs/unit-16-intent-meta-loop.md`.
- Direction (v3.0, 2026-12-07): one workflow type, `pipeline.yaml`; no separate fanout concept, no `repos:` manifest, no separate `fabriek fanout <manifest>` command. A fanout is a step type in a pipeline, alongside `agent`, `action`, `command`, and `brief_inputs`; a fanout step references a child `pipeline.yaml` and declares its entries inline. The parent pipeline runs once and can have ordinary steps before, between, and after fanout steps. The current fanout behavior is the degenerate pipeline with one fanout step.
- Superseded direction (2026-12-07): the earlier draft used the existing `repos:` fanout manifest and a parent pipeline containing a fanout step. The v3.0 direction above replaces it; the manifest and separate CLI are removed.
- V1 scope: one fanout invocation per step; success/fail plus report; no nested fanout, no fanout-level resume, no concurrency cap, no push/merge/landing, and no mixed backends. Multiple sequential fanout steps are allowed. Parent-graph routing may provide loops without new scheduler work.
- Design acceptance criterion (2026-12-07): implementing the unit must simplify and generalize the code, collapsing multiple forks into one path. In-repo and cross-repo fanout become one execution path distinguished only by resolved child pipeline paths. The existing `engine/fanout.py` and `engine/repo_fanout.py` orchestrator modules, duplicate pumps, signal handlers, tables, aggregates, and duplicate `FanoutProgress` model are removed. Their reusable pure components move into the one path. Thin adapters are an architectural smell and are not acceptable. No third path, wrapper, or compatibility shim. If the implementation cannot remove an existing fork, the design is broken and must be revised.
- Status: Requirements approved 2026-12-07T17:48:05Z (user "3", Approve & Continue). Question file: `aidlc-docs/inception/requirements/unit-16-requirement-verification-questions.md` (Q1-Q11 answered). Requirements document: `aidlc-docs/inception/requirements/unit-16-requirements.md`. Q1, Q2, Q3, Q4, Q5, Q7, Q8, and Q9 are A; Q6 is Other with no special report contract; Q10 falls back to A (no nested fanout); Q11 is B (call the existing `before_host_action` export hook). Workflow Planning approved 2026-12-07T18:28:25Z; Application Design in progress. Execution plan at `aidlc-docs/inception/plans/unit-16-execution-plan.md`. Unit 15 is independent and its Application Design is approved; Functional Design is in progress separately.
- Execution plan (2026-12-07): `aidlc-docs/inception/plans/unit-16-execution-plan.md`, approved 2026-12-07T18:28:25Z. Recommends Application Design EXECUTE, Units Generation SKIP, Functional Design EXECUTE, Keep it DRY EXECUTE, NFR Requirements EXECUTE, NFR Design SKIP, Infrastructure Design SKIP, Code Generation and Build and Test EXECUTE; User Stories SKIP.

### unit-9 (viz redesign) - COMPLETE (2026-11-04)

- Intent document: aidlc-docs/unit-9-intent-viz-redesign.md (started 2026-11-03)
- Scope: restyle the existing viz module against the normative design in planning-docs/design/ (viz-redesign-spec.md, tokens.css, pipeline-layout.js); additive /topology endpoint with flow/edges
- Functional Design: plans/unit-9-functional-design-plan.md (Q1-Q4); artifacts in aidlc-docs/construction/unit-9/functional-design/ (business-logic-model.md, business-rules.md R1-R70 + A1-A7, domain-entities.md, frontend-components.md); reference/normative-values.md
- Code Generation: plans/unit-9-code-generation-plan.md (14 steps, all complete); implemented user-driven outside AI-DLC sessions with TDD; summary in aidlc-docs/construction/unit-9/code/README.md
- Key deviations (user directives): Carbon runtime removed entirely - hand-written skin authoritative (R30/R60 restated in the viz register); resize divider dropped (sections scroll); auto expand/collapse dropped; fail edges light amber when used; thread-id click-to-copy with feedback; build tool embeds the normative reference (single-run consistency)
- Build and Test: full suite green at close: 1292 passed, 1 skipped; browser-verified (desktop + mobile emulation, theme toggle, fail-edge amber lighting, thread-id copy feedback)
- Next: unit 6 is complete as an AKS proof of concept; unit 7 intent is drafted; unit 8 remains superseded history

### unit-10 (multi-provider runtime: OpenHands + Claude Agent + Copilot) - WONTSHIP/WONTDO (2026-11-06)

Withdrawn by user directive 2026-11-06 ("Mark unit 10 as wontship", after the user ran git revert on 4a00257). Rationale: the only proven-useful piece of unit-10 was the Copilot device flow (copilot_auth.py); the OpenHandsRuntime was a pure move, and the claude/copilot drivers were built against guessed SDK interfaces - the copilot driver was proven impossible (openai-codex has no Copilot-subscription auth surface). Keeping would mean ~2,900 lines of dead machinery.

- Revert: commit 526c802 "Revert feat: construct unit unit-10 (agent dev loop)" (mechanical, zero conflicts, exactly the 31 unit-10 files removed; full suite green at 1277 passed post-revert)
- Not reverted: e31f40f "Unit 10 docs" (aidlc construction docs + audit trail remain as history) and a9a0351 "release: v0.11.1" (pyproject/engine-version/CHANGELOG match the last published wheel)
- KEEP from unit-10: Copilot device flow (copilot_auth.py, ~167 lines, self-contained, stdlib-only) - re-added with the scope fix (scope: copilot, not read:user) and overridable client_id as part of the 058 direction
- Superseded by: the 058 Copilot-as-endpoint direction - Copilot runs as an OpenAI-compatible endpoint (api.githubcopilot.com) on the existing OpenHands runtime, not a separate driver (planning-docs/058-copilot-as-endpoint.md, written 2026-11-06)
- Historical docs (requirements FR-10.x/NFR-10.x, FD/NFR/ID artifacts, intent doc, audit trail) remain as history

### 058 Copilot-as-endpoint direction (2026-11-06)

planning-docs/058-copilot-as-endpoint.md is written and implemented: Copilot
runs as an OpenAI-compatible endpoint on the existing OpenHands runtime.

- Config: `LlmConfig.headers` (forwarded as `extra_headers`), `api_key_env`
  optional plus `api_key_secret`, exactly-one validator; `SecretSpec.json_key`
  for the new `file` secret provider.
- Engine: FileProvider (secrets.py), file-backed key resolution and header
  forwarding in build_llm, re-added copilot_auth.py (scope `copilot`, env
  client-id override), `copilot-login` and `copilot-models` CLI subcommands.
- Smoke: run_smoke.py llm credential pre-flight plus a pinned-model probe;
  the provider argument (openhands|copilot) injects the llm block into a
  provider-free plan dir (tests/smoke/viz-provider); run-smoke.sh wraps
  the invocation.
- Non-token gates are green (full suite, ASCII check). Real-token gates
  (device flow, model probe, tool-call round trip, both smokes) remain
  user-run. The model-probe gate was first run 2026-11-06 and falsified the
  header set: the live endpoint rejects X-GitHub-Api-Version: 2022-11-28
  with 400 "invalid apiVersion" at /models and /chat/completions. The
  header was removed everywhere; the remaining three headers (vscode-chat,
  vscode/1.94.0, conversation-panel) are probe-accepted and the probe now
  passes (51 models). 2026-11-06 probe round two re-pinned the smoke and
  example configs: claude-opus-5.5 (pro) and claude-sonnet-5.5 (flash);
  gpt-4o-mini was dropped (Copilot chat context caps at 12288 tokens and
  killed the first smoke run) and claude-opus-4.8 was rejected (two-choice
  non-streamed responses break tool calling on the engine's path). The
  Copilot pins carry an openai/ prefix: the first mirror smoke run died on
  the brief step with "missing required Authorization header" because
  litellm routes a bare claude-* name through its Anthropic wire format;
  the openai/ prefix forces the OpenAI-compatible route (probe-reproduced).
  Third round same day: the Anthropic pins collapsed on the review step
  (tool-less narration, no verdict, ignored a direct nudge - runs
  27d01d65f858 and 91fc26500788, probe reproduced), so the pins are now
  kimi-k3 for both pro and flash with reasoning_effort high on every step
  (kimi accepts [low, high, max] only); see planning-docs/059.
  Fourth round same day: kimi-k3 failed end-to-end (run c278697c9263)
  because the Copilot gateway drops ARRAY-encoded tool results (fixed in
  the engine: force_string_serializer policy,
  src/fabriek/engine/provider_wire.py). The pins are now
  gpt-5.6-luna (pro, Responses API) and gpt-4.1 (lite, no
  reasoning_effort: any effort hard-400s on gpt-4.1), both engine-path
  probed; see planning-docs/059.
  Fifth adjustment same day: the smoke brief step now runs the default
  pro model at reasoning_effort medium (no-effort gpt-4.1 fails the
  mechanical 041 coverage gate, run 9d3f0fca20ea); dev stays on flash
  with no step effort, review pro at xhigh.
  Sixth round (2026-11-08): Anthropic pins restored. Root cause of the
  059 collapse found: the gateway splits an Anthropic model's
  non-streamed chat response into MULTIPLE choices (a narration-only
  choice with finish_reason tool_calls and an empty tool_calls list,
  plus one choice per real tool call) and the SDK read only choices[0].
  Fix: WireAdapter.merge_choices (Copilot-only) merges the choices at
  the _transport_call boundary before the SDK reads the response, and
  validate_response_shape scans every choice (commit 6fc8988, merged
  108cc29, shipped in v0.12.2). The smoke pins are openai/
  claude-opus-5.5 (pro) and openai/claude-sonnet-5.5 (flash), and the
  full smoke passed end-to-end against the fixed engine from source: run
  bdbd5597cbd6 (2026-11-08T11:33:10Z), status success, dev/test/review
  all pass, review returned a real NEEDS CHANGES verdict with findings
  on attempt 1 and APPROVED on attempt 2. planning-docs/059 closed.

### unit-11 (output-format robustness) - COMPLETE (2026-11-11)

- Intent document: aidlc-docs/unit-11-intent-output-format-robustness.md
- Origin: planning-docs/059 (the Copilot Anthropic review collapse) plus a
  live engine investigation the same day. User directive: the solution is
  not to patch Anthropic's waffle but to understand why the pipeline is so
  sensitive to output format and make it robust.
- Diagnosis: the loop routes on the shape and prose of model output at
  four control points (L1 completion from turn shape, L2 artifact capture
  from any agent prose, L3 verdict from a free-text line, L4 prose
  re-injected as context fact) plus L5 an unvalidated wire layer.
- Directions: A completion from actions (zero-action FINISHED = distinct
  failure class), B structured verdict channel, C prose degraded to
  decoration in context injection, D wire-shape invariants, E
  failure-shape-keyed retry (fail fast on structural refusals).
- Status: open questions Q1-Q5 (scope, verdict channel shape, acceptance
  criteria, prose-artifact fate, AI-DLC stage plan) - resolved through the
  FD and the Code Generation fix pass below; unit closed 2026-11-11.

### unit-11 Code Generation - review round 1 (2026-11-08)

- Implementation was reviewed uncommitted in the working tree (last
  commit at review time 55bfe3b; the fix pass landed as ed901a7). Gate
  evidence: full suite 1337 passed, 50 skipped; unit-11
  example tests 26 passed; PBT 5 passed.
- Operator static review (review.agent.md as guide): NEEDS CHANGES.
  Findings file: aidlc-docs/construction/unit-11/code/review-2026-11-08.md
  (auto-resolved into the dev step's docs by the aidlc extension's rglob).
- Operator decisions: M1 accepted (verdict-step truncation with no
  record_verdict call fails structurally as no_verdict_tool; FD amended);
  truncated-plus-empty-capture retry edge accepted as-is.
- Open findings for the next dev pass: M2, M3 (required), m4, m5 (minor).
- Outstanding acceptance: live Copilot smoke with Anthropic pins and
  Responses-path D-5 parity (Build and Test gate). The Copilot smoke with
  Anthropic pins ran 2026-11-08 and passed end-to-end (run bdbd5597cbd6,
  see planning-docs/059); the Responses-path D-5 parity check remains
  outstanding (the smoke pins ride the chat path).
- Operational note: the crashed pass-4 run was version skew (pipx-installed
  pre-unit-11 engine vs the working tree's record_verdict contract). The
  next run must execute the in-flight repo code.
- Prompt staging (2026-11-08): active sdk_agents review/qa prompts restored
  to the HEAD prose contract so the pre-unit-11 pipx engine runs; new
  record_verdict contracts staged inactive as review.agent.md.new and
  qa.agent.md.new. test_qa_prompt.py re-point at the staged file is part of
  the dev fix pass. Flip to active after the record_verdict engine is
  installed.

### unit-11 Code Generation - fix pass and close (2026-11-11, state-file catch-up)

- Fix pass committed as ed901a7 "feat: construct unit unit-11 (agent dev
  loop)" (2026-11-08), addressing every round-1 finding: M2 mechanical
  command/action output routed to its own mechanical-notes section in
  stages.py instead of the claims heading; M3 the wire monkeypatches
  registered in COMPAT-SHIMS.md with canary pins in
  tests/test_sdk_compat.py; m4 verified_state facts tagged with the
  attempt; m5 provider_wire.py asserts message/serialized length parity
  before the positional zip.
- Prompt flip committed as f03ebfc (2026-11-08): sdk_agents review/qa
  prompts now carry the record_verdict contract.
- Live Copilot smoke with the previously-collapsing Anthropic pins passed
  end-to-end 2026-11-08 (run bdbd5597cbd6; see planning-docs/059).
- Operator directive 2026-11-11: "Units 11 and 13 are done" - unit marked
  complete; the review round-1 acceptance items (FR-11.6 live smoke, D-5
  Responses-path parity probe) are closed by this directive.

### unit-12 (reporting CLI: run-history metrics + opencode wrapper + markdown report) - COMPLETE (2026-11-09)

- Intent document: aidlc-docs/unit-12-intent-reporting-cli.md (brainstormed
  with the user 2026-11-08; all three design sections approved)
- Origin: user directive that run history should answer "Is TDD effective? Is
  code review effective? Is QA effective?" etc. Shipping a permanent
  reporting capability in the library.
- Scope: new reporting module (sources/metrics/render) reading the run-state
  dir (per-run checkpoints sqlite + sandbox-audit JSONL + prose artifacts);
  mechanical-first metrics with [mechanical]/[parsed]/[claimed] provenance
  labels; aggregate dashboard + per-run deep dive markdown; CLI report
  subcommand; .opencode/commands/loop-report.md wrapper.
- Filters (D8, amended by FD-Q1): --since/--until, --status only; workspace/pipeline filters deferred; no run-metadata.json patch.
- Test-format flexibility (D7): TDD detection from exit codes and
  recipe-declared patterns, never test output text; per-format parser
  registry deferred.
- FD outcome (2026-11-08): run model corrected (run dir = one workspace,
  one thread = one run; aggregate rows per thread); FD-Q1 dropped
  workspace/pipeline filters, FD-Q2 stdout only, FD-Q3 gate verdicts +
  dev-lane audit metrics when rows survive; artifacts in
  aidlc-docs/construction/unit-12/functional-design/ (validated-model
  V1-V20 + U1-U8, domain-entities, business-rules BR-1..23,
  business-logic-model); FD plan at
  aidlc-docs/construction/plans/unit-12-functional-design-plan.md.
- Out of scope: token/cost capture and reporting (no capture exists);
  per-format output parsing; any write into run/state dirs (read-only).
- Staging (D9): lean - Functional Design (EXTSRF probe of the LangGraph
  checkpoint format) -> user-driven Code Generation -> Build and Test.
- Code Generation (2026-11-08): user-driven via the dev loop. Run succeeded
  on attempt 3/10 at 2026-11-08T20:13:21Z (all steps pass); commit 3c7aa12
  "feat: construct unit unit-12 (agent dev loop)" landed the full
  implementation + fixture-based test rewrite: src/fabriek/
  reporting/{sources,metrics,render}.py, report subcommand,
  .opencode/commands/loop-report.md, tests/test_unit12_reporting.py (27
  tests), tests/fixtures/unit12/ (PROVENANCE.md + regen_fixture.py driving
  the real engine; real sanitized msgpack dumps for 3 scenario dirs;
  synthetic rows only for corrupt-blob and legacy-prose edges). Attempt-2
  review had blocked on synthetic fixtures (postmortem fixture rule);
  attempt 3 replaced them with real engine dumps.
- Build and Test (2026-11-09): operator verification - fixtures confirmed
  genuine (real decodable msgpack checkpoints, zero machine paths after
  sanitization, regen script drives real graph/SqliteSaver/audit writer
  with only Runtime.run_agent stubbed); 27 passed 0 failed; read-only
  immutability confirmed (no -wal/-shm recreation). Follow-up 1fc2c15:
  PROVENANCE.md regen path fixed to .venv/bin/python + CHANGELOG/README
  report-command docs.
- Note: current run-status rendering can show stale/'?' current-step during
  long agent steps (store records step completions, not starts); fix
  deferred to a future unit.

### unit-13 (reporting viz extension) - COMPLETE (2026-11-11)

- Intent document: aidlc-docs/unit-13-intent-viz-reporting.md (split from the
  combined reporting intent by user directive)
- Scope: viz /runs and /runs/<id> endpoints + a runs view (list + aggregate
  metrics with the D8 filters + per-run detail) consuming the unit-12 metrics
  module directly; historical backfill of the existing runs; unit-9
  hand-written skin and tokens.
- Hard dependency on unit-12 (metrics module); ordering: unit-12 first.
- Code Generation staging (2026-11-09): charting spike artifacts staged
  at spikes/unit-13-charting/ (vendor bundles sanitized to ASCII, probe
  results, PROVENANCE.md with upstream + sanitized SHA256); the dev-loop
  run landed 2026-11-09 (see close section below).
- FD outcome (2026-11-09): FD-Q1 same server, separate page (/runs +
  /runs/<id> routes, History link on live page, report server mode);
  FD-Q2 no polling (refresh on tab switch + manual button, per-request
  computation); FD-Q3 structured metric cards with provenance badges +
  charts; FD-Q4 charting software selection resolved by user-run spike:
  ECharts 6.1.0 common bundle (vendored, pinned SHA256
  61f13280aba3161f77fc801bf5f9c786f55f10432153a0683fc5cc0700b013d5,
  Apache-2.0, SVG renderer, 715,020 bytes inlined; a11y validated via AX
  tree data exposure; Chart.js runner-up, hand-roll fallback). Selection
  process + validated model: planning-docs/unit-13-charting-selection.md.
  Artifacts: aidlc-docs/construction/unit-13/functional-design/
  {domain-entities,business-rules,business-logic-model}.md + plan
  (aidlc-docs/construction/plans/unit-13-functional-design-plan.md).
- Filters (superseding the intent's D8 mention): unit-12 v1 filters only
  (since/until/status); pipeline/workspace filters deferred by unit-12 FD-Q1.

### unit-13 Code Generation and close (2026-11-11, state-file catch-up)

- Code Generation landed as 01d1e42 "feat: construct unit unit-13 (agent
  dev loop)" (2026-11-09): viz /runs endpoints and view (runs_view.py,
  runs.html + runs.js), ECharts common bundle inlined from the sanitized
  spike vendor, tests/test_unit13_runs_viz.py, frontend/viz-register.md.
  Shipped in v0.14.0 and later releases.
- State-file gap: the CG run was never recorded here at the time (this
  section still said dev-loop run pending until the 2026-11-11 catch-up).
- Operator directive 2026-11-11: "Units 11 and 13 are done" - unit marked
  complete.

### unit-6 Functional Design (2026-11-30)

- Functional Design [x] APPROVED by the user 2026-11-30. Artifacts:
  aidlc-docs/construction/unit-6/functional-design/{business-logic-model,
  business-rules,domain-entities,frontend-components}.md + validated-model.md
  (V1-V17) + probe-runbook.md. All five EXTSRF probes executed on the
  personal free-tier AKS cluster (fabriek-probe, parked via az aks stop);
  no blocking findings. FD answers: FD-1 personal free-tier AKS (employer
  cluster remains eventual target), FD-2 manual triggers, FD-3 fanout driver
  local, FD-4 ~50Gi default PVC, FD-5 aggregation per repo, FD-6 opaque
  viewer id header.

### unit-6 NFR Requirements (2026-11-30)
- [x] APPROVED (user: "agreed, k8s client library it is", 2026-11-30T21:10:00Z)
- Artifacts: aidlc-docs/construction/unit-6/nfr-requirements/{nfr-requirements.md, tech-stack-decisions.md}
- Tech stack: kubernetes==36.0.3 (software-selection, docs k8s-client-selection.md + k8s-client-spike-results.md + k8s-client-test-results.md); stdlib ThreadingHTTPServer API; API-owned SQLite; K8s secrets first slice (Key Vault later behind SecretSpec); internal-only exposure; logs+JSONL+viz; src/fabriek/cluster/ + [cloud] extra.

### unit-6 Infrastructure Design (2026-12-01)
- [x] APPROVED (user: "approved", 2026-12-01T09:10:00Z)
- Artifacts: aidlc-docs/construction/unit-6/infrastructure-design/{infrastructure-design.md, deployment-architecture.md}; shared-infrastructure.md items 8-10 added
- Key decisions: ClusterIP-only viz/API (no public surface ever), API-driven worker autoscale 1-30 (20-30 run target), per-run PVC ~50Gi + 5Gi API PVC, az acr import supply chain, plain YAML + fabriek cluster apply, employer pool 4 vCPU/16GB + autoscaler.
- Infrastructure Evidence Findings: none (all claims carry provenance to V1-V17).

### unit-6 License flip (2026-12-01, ahead of generation)
- [x] FR-6.11 executed early at user request: LICENSE = AGPL-3.0 text, pyproject license = "AGPL-3.0". Commit 8b77cb1, pushed. Published PyPI/GHCR artifacts stay Apache-2.0 (prospective).
- [x] FR-6.11 superseded 2026-12-13 by planning-docs/098: core relicensed to Apache-2.0 with a broad-grant CLA. Published AGPL artifacts remain AGPL.

### unit-6 Proof-of-Concept closeout (2026-12-05)
- [x] Unit 6 marked COMPLETE AND SUCCESSFUL as an AKS proof of concept.
- [x] Closeout record added: `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md`.
- [x] Unit-6 intent, construction docs, plans, and requirements carry the PoC status.
- [x] The implementation remains on `loop/fanout/unit-6` (PR #3); it is not merged and will not be deployed.
- [x] Unit 7 rescoped to the local shared-core refactor with an internally pluggable named backend registry and factory; requirements drafted 2026-12-05 and awaiting approval. Docker is the only supported production backend. A test-only host-process backend runs a minimal real pipeline through the real factory to prove selection and the seam without Docker.
- [x] Unit 14 intent drafted for the public backend plugin API: explicit module:Class registration through the pipeline extensions: list, versioned contract, compatibility and deprecation policy, documentation and conformance, and the trust boundary for installed plugin code.
- [x] Unit 15 intent drafted for the Kubernetes/AKS backend as an external plugin that consumes the unit-14 contract; it carries the unit-6 reuse matrix, and local fanout and viz remain local for now.
- [x] Unit 16 intent drafted for a meta-loop: a fanout step type inside a parent pipeline covering in-repo and cross-repo fanout, with an aggregate verdict and report as the first cross-repo QA use case. Requirements approved 2026-12-07T17:48:05Z at `aidlc-docs/inception/requirements/unit-16-requirements.md`, Q1-Q11 answered; Workflow Planning approved 2026-12-07T18:28:25Z; execution plan at `aidlc-docs/inception/plans/unit-16-execution-plan.md`; Application Design in progress; design acceptance criterion requires one path with the old in-repo and cross-repo fanout orchestrator modules removed, not adapted; ubiquitous language fixes `fanout` as a step type in `pipeline.yaml`.

### unit-14 Requirements Analysis (2026-12-06)
- [x] Requirements document approved: `aidlc-docs/inception/requirements/unit-14-requirements.md`, status REQUIREMENTS APPROVED (2026-12-06T18:51:56Z). Question file: `aidlc-docs/inception/requirements/unit-14-requirement-verification-questions.md`.
- [x] Workflow Planning: `aidlc-docs/inception/plans/execution-plan.md` created, status APPROVED (2026-12-06). Application Design: `aidlc-docs/inception/plans/application-design-plan.md` created, status APPROVED; Q-AD1 answered B; Q-AD2 answered A; Q-AD3 answered A; Q-AD4 answered A; Q-AD5 answered A; Q-AD6 answered A; Q-AD7 answered A; Q-AD8 answered A; Q-AD9 answered A; Q-AD10 answered A with PBT; all questions answered; Functional Design approved at 2026-12-06T20:19:13Z; Keep it DRY approved at 2026-12-06T20:22:05Z; NFR Requirements approved at 2026-12-06T20:29:59Z; Code Generation plan approved for planning at 2026-12-06T20:32:42Z; implementation not started per user instruction "Do NOT write code"; no source or test code written; code plan at `aidlc-docs/construction/plans/unit-14-code-generation-plan.md`; NFR artifacts under `aidlc-docs/construction/unit-14/nfr-requirements/`; NFR plan at `aidlc-docs/construction/plans/unit-14-nfr-requirements-plan.md`.
- [x] Q2 answered A: use the existing pipeline `extensions:` list with explicit `module:Class` refs; the extension's `register(registry)` calls a public registry protocol `add_backend(provider)`; no Python entry-point discovery. A separate `backends:` list is rejected.
- [x] Documentation acceptance criterion: the public PyPI page and linked docs must let an external agent, given only the PyPI URL, implement, package, register, test, and select an AKS backend without reading fabriek source.
- [x] Q1 answered B: a stable `fabriek.plugin` module inside the main `fabriek` distribution; external plugins depend on `fabriek` but import only that module. A loader-time import audit and contract tests enforce the boundary; a separate distribution is deferred.
- [x] Contract-compatibility acceptance criterion: unit 14 must ship tests pinning the public import surface, value types, lifecycle signatures, capability and error taxonomy, version compatibility, and serialization or round-trip behavior.
- [x] Q3 answered A: add `--backend NAME` to run and fanout plus `fabriek backend list` and `fabriek backend inspect NAME`; Docker remains the default.
- [x] Q4 answered A: publish the unit-7 async run-scoped lifecycle: prepare, provision, execute, export, cancel, and close, with public request, result, capability, and error value types.
- [x] Q5 answered A: plugins receive only explicit configuration, the workspace or prepared input, and the documented execution request; no inherited environment, secret store, or control-plane credentials.
- [x] Q6 answered A: plugins are trusted in-process code with the operator's privileges and are responsible for their own sandboxing; fabriek is the driver only. A plugin may run on the local system for an operator who does not want sandboxing and wants a mechanical orchestrator.
- [x] Q7 answered A: cancellation, workspace import, workspace export, and remote durable status are optional capabilities. Streaming logs are mandatory in the first public contract because the viz streams logs; a backend without a log or event stream must fail loudly. Docker and local host runners stream stdout/stderr; Kubernetes streams pod or Job logs.
- [x] Q8 answered A: each plugin declares its public API major version. Fabriek accepts the same major, supports all minor releases on that major version, and refuses an incompatible plugin at load time with a diagnostic naming both versions.
- [x] Q9 answered A: Docker remains the built-in default and implements the public contract; the public conformance suite runs against it; the repository ships one usable local host-process backend plugin bundled with Fabriek. The bundled local backend plugin is a real local executor for trusted pipelines, not a stub.
- [x] Q10 answered A: ship a pytest-based conformance suite and a usable bundled local backend plugin. Fabriek CI runs it against Docker and the bundled local backend plugin to protect the public contract. External authors can run it themselves; it is not an approval or support gate. Unit 15 runs it as our own release check, not a support promise.
- [x] Q11 answered A: wrap plugin exceptions in the public backend error taxonomy, fail the run, attempt cleanup, and never report success for a plugin failure. Cancellation and cleanup are deterministic and bounded where the contract can enforce them.
- [x] Q12 answered A: one backend applies to the whole fanout invocation; mixed-backend fanout is out of scope.
- No code generation has started for unit 14.

### Unit-14 Q10 support framing correction (2026-12-06)

- Q10 was reframed: fabriek does not approve, certify, or support external plugins. The conformance suite is a self-service compatibility tool, not an approval gate. Fabriek CI runs it against Docker and the bundled local backend plugin to protect the public contract. External authors may run it themselves; unit 15's own plugin runs it as our release check, not as a support promise. The only technical gates are the load-time major-version check and capability checks. Recorded in the question file and audit.
- Timestamp: 2026-12-06T18:41:51Z
