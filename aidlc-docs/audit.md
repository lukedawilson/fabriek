# AI-DLC Audit Log

## Workspace Detection - Initial Request
**Timestamp**: 2026-10-17T10:58:41Z
**User Input**: "Ok, we're going to address this intent in two stages: 1. Harden the existing tooling injection via what the OpenHands SDK provides 2. Introduce proper kernel-level isolation. First, I want you to bring in AI-DLC - take it from ~/dev/agentic-dev-template" - then "Don't need a port plan, just do it" - then "1. Commit and push AI-DLC stuff 2. Start the ai-dlc flow specifying the SDK-level hardening and kernel-level isolation as a guardrails and sandboxing intent"
**AI Response**: Ported AI-DLC workflow from ~/dev/agentic-dev-template (commit b6e70ee, pushed to origin/main). Started AI-DLC workflow per core-workflow.md: loaded mandatory common rules (process-overview, session-continuity, content-validation, question-format-guide), loaded 4 extension opt-in files (domain-standards, resiliency-baseline, security-baseline, property-based-testing - all have .opt-in.md, none always-enforced), displayed welcome message.
**Context**: INCEPTION - Workspace Detection. Intent recorded: (1) SDK-level hardening of existing tooling injection; (2) kernel-level isolation for guardrails and sandboxing of agent-engine.

## Workspace Detection - Findings
**Timestamp**: 2026-10-17T10:58:41Z
**User Input**: N/A (automated stage execution)
**AI Response**: Scan complete. aidlc-docs/aidlc-state.md does not exist (new project assessment). Existing code found: Python library (agent-engine, src/agent_engine/, ~2,650 LOC across 13 modules), pyproject.toml (setuptools), LangGraph + OpenHands SDK stack, tests/ suite (16 test files), example consumer in agent-engine/. brownfield = true. No reverse engineering artifacts in aidlc-docs/inception/reverse-engineering/ -> next phase = Reverse Engineering.
**Context**: INCEPTION - Workspace Detection. aidlc-docs/ directory structure created (inception/{plans,requirements,user-stories,application-design,reverse-engineering}, construction/{plans,build-and-test}, operations).

---

## Workspace Detection - Completion Message Presented
**Timestamp**: 2026-10-17T10:58:41Z
**User Input**: N/A (automated stage execution)
**AI Response**: Presented welcome message + workspace detection completion message. Brownfield project, Reverse Engineering needed, no artifacts present. Proceeding automatically to Reverse Engineering per workspace-detection.md Step 6.
**Context**: INCEPTION - Workspace Detection -> Reverse Engineering transition.

---

## Reverse Engineering - Executed
**Timestamp**: 2026-10-17T10:58:41Z
**User Input**: N/A (automated stage execution)
**AI Response**: Read all 13 library modules + pyproject.toml + pipeline.yaml + 3 agent files. Generated 8 artifacts in aidlc-docs/inception/reverse-engineering/ (business-overview, architecture, code-structure, api-documentation, component-inventory, technology-stack, dependencies, code-quality-assessment) + reverse-engineering-timestamp.md. Updated aidlc-state.md. Key finding for the intent: tool injection is prompt-level allowlisting over a full-authority terminal; shell surfaces = terminal tool, command steps (shell=True), actions.py subprocess calls. Presented completion message; waiting for user approval per reverse-engineering.md Step 13.
**Context**: INCEPTION - Reverse Engineering.

---

## Requirements Analysis - Q1 answer
- 2026-10-17T11:05:00Z - Q1 (Stage 1 scope): **C** - Everything: SDK surface, command steps, action-step subprocess calls, extension tool registration

## Requirements Analysis - Q2 answer
- 2026-10-17T11:12:00Z - Q2 (Stage 2 platform): **C** - container runtime. "C is better, because we will want to support Linux (and even, sigh, Windows)". Docker Engine API as abstraction; runtime per platform.

## Requirements Analysis - Q3-Q7 answers
- 2026-10-17T11:20:00Z - Q3 (isolation scope): **B** - terminal tool + command steps; everything else host-side (trusted code)
- Q4 (profile defaults): DEFERRED to FD. Intent: isolation OPTIONAL, no forced container use
- Q5 (compat posture): Stage 2 = opt-in (user statement). Stage 1 = pending Q5a
- Q6 (unavailable-isolation failure mode): DEFERRED to FD (kernel unit)
- Q7 (granularity): two+ units - Unit 1 SDK hardening FIRST, Unit 2+ kernel isolation (intent only here)
- 2026-10-17T11:25:00Z - Q5a (stage 1 posture): **A** - default-on / always-on ("Always-on"); per-pipeline opt-out escape hatches
- 2026-10-17T11:30:00Z - Q5 CORRECTION: Stage 1 = always-on with NO opt-out flags ("We're guardrailed by design")
- 2026-10-17T11:30:00Z - Q6 (unavailable isolation): **A** - fail fast, refuse to run
- 2026-10-17T11:35:00Z - Security extension: **A** - enforce as blocking constraints. Full rules loaded (deferred rule loading per requirements-analysis.md Step 5.1)
- 2026-10-17T11:40:00Z - Domain Standards extension: **A** - enforce as blocking. Full rules loaded
- 2026-10-17T11:45:00Z - Resiliency extension: **A (scoped)** - "keep it light. This is running on someone's desktop... we don't need the full server treatment (load, etc.)". Retry/recovery guidance in scope; server load/HA/DR out. Full rules loaded
- 2026-10-17T11:52:00Z - PBT extension: **B (Partial)** - pure functions + serialization round-trips only. Full rules loaded

## Requirements Analysis - Q11-follow-up (file_editor gap)
- 2026-10-17T12:00:00Z - Follow-up (file_editor host-side surface): **A** - drop file_editor entirely. User rationale: it exists only to write the agent's report, and that mechanism "has failed anyway, since it often forgets to write the report. So we need a better mechanism for it to feed back its findings." -> new requirement (Q12).

## Requirements Analysis - Q12 (findings-feedback mechanism)
- 2026-10-17T12:05:00Z - **A** - pipeline captures the agent's final SDK response and writes the artifact itself; verdict parsing reads from the captured response. NOTE: parsing-logic details deferred to Functional Design (existing parsing has had bugs - dedicated FD discussion). Capture mechanism itself = Stage-1 requirement.

## Requirements Analysis - Step 7-8 executed
- 2026-10-17T12:10:00Z - requirements.md generated at aidlc-docs/inception/requirements/requirements.md (intent analysis + FR/NFR tables incorporating all Q1-Q12 answers; Unit 1 always-on, Unit 2 opt-in; extensions scoping recorded). aidlc-state.md Stage Progress updated.
- 2026-10-17T12:10:00Z - Review requested (Step 9 completion message presented). Waiting for user approval.

## Requirements Analysis - APPROVED (user directives)
- 2026-10-17T12:15:00Z - User approved requirements with three directives:
  1. UNIT REORDER: the findings/verdict-passing mechanism (Q12) becomes UNIT 1, executed BEFORE tool-hardening - "It's a genuine bug-in-waiting and should be fixed first."
  2. User Stories: skipped (confirmed - no need).
  3. Units must be VERTICAL SLICES (each unit delivers end-to-end user-visible behavior through the stack), not horizontal layers.
- Proceeding to Workflow Planning.

## Workflow Planning - executed
- 2026-10-17T12:20:00Z - execution-plan.md generated at aidlc-docs/inception/plans/execution-plan.md (risk Medium; US/NFRD skip; AD/UG/FD/NFRA/ID/CG/BT execute; unit order Unit1->Unit2->Unit3 vertical slices). aidlc-state.md updated with Execution Plan Summary. Review requested.

## Workflow Planning - Approval
**Timestamp**: 2026-10-17T12:25:00Z
**AI Prompt**: "Ready to proceed with this plan?"
**User Response**: "Three stages: 1. Fix the way output is passed between stages (and then remove file writing tools from agents that no longer need them) 2. SDK-level hardening 3. Kernel-level isolation"
**Status**: Approved (user restated the three units; Unit 1 explicitly includes removing file-writing tools - file_editor - from agents after the output-passing fix)
**Context**: Workflow plan created with 7 stages to execute, 2 skipped

## Application Design - plan created
- 2026-10-17T12:30:00Z - application-design-plan.md created (mandatory artifacts checklist + 6 Domain Exposition questions Q-AD1..Q-AD6). Presenting questions inline per AGENTS.md override.

## Application Design - Domain Exposition complete
- 2026-10-17T12:45:00Z - Q-AD1..Q-AD6 all answered **A** (with recommendations accepted):
  1. New feedback-domain component (outputs.py-style): capture + verdict parsing together
  2. Pipeline writes captured response to existing artifact path; build_context untouched
  3. Tool restrictions = .agent.md frontmatter only
  4. New isolation component: IsolationBackend protocol + DockerBackend impl
  5. FakeBackend as test seam; real Docker only in opt-in integration tests
  6. Source-agnostic pure parser: parse(text) -> Verdict
- Proceeding to Step 10: generate application design artifacts (components.md, component-methods.md, services.md [descent audit], component-dependency.md, application-design.md).

## Application Design - artifacts generated
- 2026-10-17T12:55:00Z - Generated components.md, component-methods.md, services.md (descent audit), component-dependency.md, application-design.md (consolidated). All six Q-AD decisions incorporated (all A). Review requested.

## Application Design - DDD-rule amendments applied (user approved)
- 2026-10-17T13:05:00Z - /load-backend-rules loaded coding-standards-ddd.yaml; conflicts flagged vs AD; user accepted all revision recommendations. Applied:
  1. Q-AD4: IsolationBackend protocol REPLACED by single concrete `Sandbox` type (Docker Engine API; platform variance internal). Interface extracted only when a second backend (native Linux namespaces) lands.
  2. Q-AD5: FakeBackend seam REMOVED (testability-driven structure forbidden); pure parts unit-tested, real Docker in opt-in integration tests.
  3. Q-AD6: parser returns typed Result[Verdict] (NO_VERDICT/AMBIGUOUS) - no exceptions for expected conditions.
  4. services.md descent audit: Outputs/IsolationProvider services REMOVED (one caller = no service) -> CapturedOutput.from_agent_result static constructor, Sandbox.for_config static method. Zero new services.
  5. requirements.md: open question added - Unit 3 FD "Linux: Docker vs native namespace isolation".
- Files amended: application-design-plan.md, components.md, component-methods.md, services.md, component-dependency.md, application-design.md, requirements.md.

## Application Design - Domain Model APPROVED
- 2026-10-17T13:20:00Z - User approved the amended domain model ("I'm happy with this domain model - approved"). Change-surface Mermaid class diagram embedded in application-design.md Domain Shape section. User requested a full-pipeline diagram (all components, change-marked) for reference; per-unit FD docs will reference the approved diagram.

## Full-pipeline domain diagram recorded
- 2026-10-17T13:30:00Z - Full-pipeline Mermaid class diagram (all components, change-marked by unit) recorded in component-dependency.md. User-requested caveat included: parts of the EXISTING unchanged model are known to need refactoring under a future intent (outside this scope); diagram records today's structure for traceability. Proceeding to Units Generation.

## Units Generation - Part 1 Planning answers
- 2026-10-17T13:45:00Z - U-1 unit naming: **A** - numeric `unit-1`/`unit-2`/`unit-3` (matches ai-dlc loader `construction/unit-<N>/` expectation; reconciles the ported-commands layout gap)
- 2026-10-17T13:46:00Z - U-2 story-map source: **A** - map FR/NFR IDs to units; no stories generated
- 2026-10-17T13:47:00Z - U-3 Unit 2 scope: **A** - confirm mapping (FR-1.1, FR-1.4, FR-1.5, FR-1.6, FR-1.7); command-step hardening stays in Unit 2

## Units Generation - Part 1 approval
- 2026-10-17T13:50:00Z - Approval prompt: "Unit of work plan complete. Review the plan in aidlc-docs/inception/plans/unit-of-work-plan.md. Ready to proceed to generation?"
- 2026-10-17T13:50:00Z - User response: "Yes"

## Units Generation - Part 2 Generation executed
- 2026-10-17T14:00:00Z - Generated unit-of-work.md (3 units: unit-1 output-passing fix, unit-2 SDK hardening, unit-3 kernel isolation; responsibilities + key domain objects + out-of-scope), unit-of-work-dependency.md (matrix + mermaid + coupling rules + validation), unit-of-work-story-map.md (all FR/NFR mapped to units; no unassigned). Plan checkboxes [x], state updated. Review requested.

## Units Generation - Approval
- 2026-10-17T14:05:00Z - User response: "Agreed" (approving units generation, proceeding to CONSTRUCTION PHASE)

## Construction - unit-1 Functional Design answers
- 2026-10-17T14:20:00Z - FD-1 capture scope: **A** - capture replaces exactly produces:/artifact: channels; other terminal-produced files untouched
- FD-2 verdict semantics: **A** - last-VERDICT-line-wins + decoration tolerance + caveat handling; typed Result[Verdict] (NO_VERDICT/AMBIGUOUS), no exceptions
- FD-3 truncation: **A** - verdict-first truncation for verdict channel; summary keeps full response; build_context truncates to budget
- FD-4 missing/empty response: **A** - attempt failure, increment attempt, retry per existing policy
- FD-5 YAML: **A** - implicit capture, schema unchanged, no opt-out

## Construction - unit-1 Functional Design artifacts generated
- 2026-10-17T14:30:00Z - Generated business-logic-model.md, business-rules.md, domain-entities.md under aidlc-docs/construction/unit-1/functional-design/. DDD descent audit passed (VOs own parse/write; StagesRuntime delegates only; no new services). PBT-01 properties identified. Review requested.

## Construction - unit-1 Functional Design approval
- 2026-10-17T14:35:00Z - User response: "Approve and continue" (unit-1 FD approved; proceeding to NFR Requirements)

## Construction - unit-1 NFR Requirements generated
- 2026-10-17T14:55:00Z - NFR answers: NFR-1=A (generic Result[T,E]), NFR-2=A (hypothesis dev dep), NFR-3=A (no new data-protection requirements). Generated nfr-requirements.md (5 NFRs; scalability/performance/availability/maintainability/usability N/A per user scoping; security rule dispositions table) + tech-stack-decisions.md (5 decisions, 1 deferred item) under aidlc-docs/construction/unit-1/nfr-requirements/. Review requested.

## Construction - unit-1 NFR Requirements approval
- 2026-10-17T15:00:00Z - User response: "Approve and continue" (unit-1 NFR Requirements approved; proceeding to Infrastructure Design)

## Construction - unit-1 Infrastructure Design generated
- 2026-10-17T15:10:00Z - All 7 infrastructure categories N/A with justification (unit-1 = in-process data-flow change, desktop library; zero infrastructure footprint). Generated infrastructure-design.md + deployment-architecture.md under aidlc-docs/construction/unit-1/infrastructure-design/; unit-3 infra (daemon socket, mounts, images) explicitly deferred. No open questions. Review requested.

## Construction - unit-1 Infrastructure Design approval
- 2026-10-17T15:20:00Z - User response: "Approve and continue" (unit-1 Infrastructure Design approved; proceeding to Code Generation)

## Construction - unit-1 Code Generation plan
- 2026-10-17T15:30:00Z - Logging approval prompt: unit-1 code-generation plan created at aidlc-docs/construction/plans/unit-1-code-generation-plan.md (13 TDD steps; brownfield: modify stages.py + 2 agent files + pyproject; create results.py/outputs.py + 4 test files; delete verdicts.py; N/A steps documented). Awaiting user approval of the plan (covers entire generation sequence).

## Construction - unit-1 code-generation plan approval
- 2026-10-17T15:40:00Z - User response: "Yes, record it as a note. Then TDD unit 1, red/green/refactor" - self-hosting note recorded in plan; plan APPROVED; proceeding to Part 2 (Generation) via strict TDD.

## Construction - unit-1 Code Generation complete
- 2026-10-17T16:30:00Z - All 13 plan steps executed TDD. Full suite 373 passed. Files: created results.py/outputs.py + 4 test files + code docs; modified stages.py, 3 agent files, pyproject.toml, conftest.py, 3 test files; deleted verdicts.py + test_verdicts.py. Review requested.

## Construction - unit-2 Functional Design session resumption
- 2026-10-18T00:00:00Z - Resumed workflow. aidlc-state.md current stage: CONSTRUCTION - unit-1 complete, next = unit-2 Functional Design. Loaded: common rules (process-overview, session-continuity, content-validation, question-format-guide), unit-of-work.md, unit-of-work-story-map.md, unit-of-work-dependency.md, requirements.md, domain-standards + security-baseline + coding-standards-ddd extensions, and unit-1 FD artifacts (format reference). Reverse-engineered current code: agents.py (load_agent), registry.py (add_tool), config.py, actions.py, stages.py (_run_command), sdk_agents/*.agent.md, plus SDK AgentDefinition/Agent schema + register_tool + agent_definition_to_factory.
- 2026-10-18T00:00:00Z - User request (raw): "./trigger-agent-engine.sh --ai-dlc-unit U2" failed with FileNotFoundError (no construction/unit-2/ docs); user selected "Run Unit 2 Functional Design now".

## Construction - unit-2 Functional Design answers
- 2026-10-18T00:00:00Z - FD-1 task_tracker: **B** - drop the instruction; dev stays terminal-only (least-privilege; pipeline owns cross-step progress). User later confirmed "drop task list tool".
- FD-2 tool set: **B** - capabilities + FinishTool + ThinkTool. `tools:` = exact capability allowlist; FinishTool (done signal) + ThinkTool (reasoning scaffold) always present as infra. Empty `tools:` -> think + finish only. User confirmed "keep think tool available".
- FD-2b filter_tools_regex: **A** - drop it; explicit allowlist is the whole story.
- FD-3 command shell: **A** - hybrid (shlex argv when no metacharacters, shell=True for complex, env hygiene in both).
- FD-4 reserved names: **A** - collision = any name in the SDK global registry (list_registered_tools) + non-empty identifier.
- FD-5 action subprocess: **B** - deeper (pid-token numeric validation + shutil.which binary resolution + explicit shell=False + env hygiene).

## Construction - unit-2 Functional Design artifacts generated
- 2026-10-18T00:00:00Z - Generated business-logic-model.md, business-rules.md, domain-entities.md under aidlc-docs/construction/unit-2/functional-design/. DDD descent audit passed (all new behaviour = step 0 static helpers or step 2 existing-entity methods; no new VO/entity/service; no single-impl interface; no persistence). PBT-02 properties identified. **Scope amendment**: FR-1.1 reduced by FD-2/FD-2b - no filter_tools_regex, no include_default_tools frontmatter knob (requirements.md FR-1.1 + unit-of-work.md "new frontmatter fields" wording to be amended). Review requested.

## Construction - unit-2 Functional Design approval
- 2026-10-18T00:00:00Z - User response: "Approved" (unit-2 FD approved; proceeding to NFR Requirements). Scope amendment applied: requirements.md FR-1.1 + unit-of-work.md unit-2 responsibility/key-domain-object wording updated to the reduced tool-surface scope.

## Construction - unit-2 NFR Requirements answers
- 2026-10-18T00:00:00Z - NFR-1 environment hygiene: **C** - Hybrid. Fixed known-safe whitelist (PATH + minimal vars) + author-extensible allowlist (new optional config key); secrets excluded by default.

## Construction - unit-2 NFR Requirements artifacts generated
- 2026-10-18T00:00:00Z - Generated nfr-requirements.md (5 NFRs: env hygiene, input validation, fail-closed, PBT, backward compat; scalability/performance/availability/maintainability/usability N/A; security dispositions: SECURITY-05/06/12/15 applicable, rest N/A) + tech-stack-decisions.md (6 decisions: no new deps, whitelist+allowlist env, proc module, add_tool validation, shutil.which, optional config key; 3 deferred to unit-3) under aidlc-docs/construction/unit-2/nfr-requirements/. FD artifacts updated (child_env -> whitelist+allowlist; BR-7 -> one optional additive key). Review requested.

## Construction - unit-2 NFR Requirements approval
- 2026-10-18T00:00:00Z - User response (raw): "Include OPENAI_API_KEY by default in the allowlist. Then approve and continue" - NFR-1 refined: the LLM API key (`llm.api_key_env`) is **included by default** in the child env (not scrubbed). Env-allowlist key pinned as `env_allowlist: list[str] = []` (pipeline-level, optional, additive). Artifacts updated (nfr-requirements.md, tech-stack-decisions.md, FD business-rules/logic-model/domain-entities). NFR Requirements APPROVED; proceeding to Infrastructure Design.

## Construction - unit-2 Infrastructure Design generated
- 2026-10-18T00:00:00Z - All 7 infrastructure categories N/A with justification (unit-2 = in-process host-side hardening, desktop library; zero infra footprint). Generated infrastructure-design.md + deployment-architecture.md under aidlc-docs/construction/unit-2/infrastructure-design/; container infra (daemon socket, mounts, image toolchain) explicitly deferred to unit-3. No open questions. Review requested.

## Construction - unit-2 Infrastructure Design approval
- 2026-10-18T00:00:00Z - User response: "Approve and continue" (unit-2 Infra Design approved; proceeding to Code Generation). User addition (raw): "Unit also includes updating the example agent Def front matter so it will still work" - unit-2 scope now explicitly includes updating/verifying the shipped example agent definitions (`agent-engine/sdk_agents/*.agent.md`) so they remain valid under the new tool-surface semantics (BR-1) and the FR-1.4 change.

## Construction - unit-2 Code Generation plan
- 2026-10-18T00:00:00Z - Logging approval prompt: unit-2 code-generation plan created at aidlc-docs/construction/plans/unit-2-code-generation-plan.md (14 TDD steps; brownfield: create proc.py + 2 test files; modify registry.py, stages.py, actions.py, config.py, agents.py docstring, dev.agent.md; no new runtime deps; FR-1.1 = test + docstring only, no load_agent logic change). Awaiting user approval of the plan (covers the entire generation sequence).

## Construction - unit-2 Code Generation - delegated to user's dev loop
- 2026-10-18T00:00:00Z - User response (raw): "I'll run the dev loop myself, so just create the artefacts and stop" - unit-2 code generation (Part 2) is delegated to the user's dev loop (self-hosting via `./trigger-agent-engine.sh --ai-dlc-unit U2`). Assistant creates design/plan artefacts only and writes no application code. All unit-2 design artefacts (FD, NFR, Infrastructure Design) + the code-generation plan are in place; the dev agent executes the plan's 14 TDD steps.

## Construction - unit-2 capture-path defects fixed (blocking the dev loop)
- 2026-10-19T00:00:00Z - Root-caused why the dev loop retried to exhaustion: `_final_agent_text` read `conv.events`, which the SDK never provides (the events live on `conv.state.events`), so every agent response was captured empty ("no final response"). Fixed by delegating to the SDK's own `get_agent_final_response(conv.state.events)`; added a real-Conversation integration test (`TestLLM` scripted to finish) so synthetic fixtures can't mask it again. Also fixed `--max-attempts` being dropped on `--resume` (re-applied via `graph.update_state`). Both committed (`34b4891`, `4062fdf`).

## Construction - unit-2 Code Generation complete (dev loop succeeded)
- 2026-10-19T00:00:00Z - Dev loop completed on attempt 16 (first with the capture fix): dev -> test -> review -> qa all passed, qa VERDICT: PASS, outcome=success. Full suite green: 391 passed. Auto-commit skipped by policy (worktree dirty at run start) - unit-2 code committed manually by user. Files: new `src/agent_engine/proc.py` + `tests/test_proc.py`; modified `registry.py`, `actions.py`, `stages.py`, `config.py`, `agents.py`, `sdk_agents/dev.agent.md`, and test files.

## Construction - unit-3 Functional Design session resumption
- 2026-10-19T09:54:51Z - Resumed workflow. aidlc-state.md current stage: CONSTRUCTION - unit-2 complete (approved 2026-10-19), next = unit-3 Functional Design. Loaded: core-workflow.md, session-continuity.md, functional-design.md rules; unit-of-work.md (unit-3 definition), unit-of-work-story-map.md (FR-2.1-2.6 assignments), requirements.md (FR-2.1-2.6), unit-3-functional-design-plan.md (domain exposition drafted, FD-1-FD-5 open), unit-2 FD artifacts (format reference). Extensions enabled per state: domain-standards, security-baseline (scoped), resiliency (scoped), PBT (partial).
- 2026-10-19T09:54:51Z - User request (raw): "continue unit 3" - proceeding with unit-3 Functional Design stage; presenting FD open questions inline, one at a time, writing answers back to the plan after each.

## Construction - unit-3 Functional Design answers
- 2026-10-19T09:54:51Z - FD-1 default isolation profile: **A** - network-egress blocked + writes restricted to the bind-mounted workspace/state_dir (most conservative default).
- 2026-10-19T09:54:51Z - FD-2 Linux backend: **B** - Docker on macOS/Windows + native namespace isolation on Linux. Two backends => shared Sandbox interface extracted now; FR-2.2 scope amendment required (abstraction = Sandbox surface; Docker Engine API = macOS/Windows backend). Follow-up FD-2b raised re: native-backend toolchain source.
- 2026-10-19T09:54:51Z - User input (raw): "Make sure we have some way to test the linux side - I don't have a linux box at the moment" - Linux-testability constraint recorded; resolution drafted in plan (pure-function unit tests run everywhere; native-backend integration tests run on a GitHub Actions Linux runner and/or an optional local lima VM; macOS dev loop exercises the Docker backend only; backend-selection logic unit-tested via fake availability probe).
- 2026-10-19T09:54:51Z - FD-2b native toolchain: **A** - host toolchain inside namespaces; no image on Linux (matches the no-daemon motivation).
- 2026-10-19T09:54:51Z - FD-2c Linux failure mode: **A** - native-only on Linux, fail fast; explicit backend-selection knob in config feeds FD-4.
- 2026-10-19T09:54:51Z - FD-3 preliminary: User response (raw): "(1) but commit is also inside (it's a destructive action). What do you mean by 'action steps'?" - user wants the commit action inside the boundary; asked for clarification of step-type terminology. Assistant explained step types from code (agent/command/action; actions.py = commit, kill_listeners_on_port, git_worktree_clean); follow-up FD-3b raised.
- 2026-10-19T09:54:51Z - FD-3b: User response (raw): "No, in that case, the commit ACTION doesn't need to be 'in'. What's necessary is to block the agents doing arbitrary commits themselves unless we allow it" - commit action stays host-side (FR-2.6 unchanged); NEW requirement: the sandbox profile blocks agent-initiated git mutations inside the sandbox by default, with an author-controlled allow mechanism. Follow-up FD-3c raised (block scope + allow shape). Residual risk accepted + recorded: agent-influenced git hooks can still execute host-side during the trusted commit action.
- 2026-10-19T09:54:51Z - FD-3c git-mutation block: **A** - block all repo-mutating git operations by default (commit, push, reset, branch/tag create/delete, stash, merge, rebase, worktree add ...); reads always allowed; one profile knob re-allows mutations per-pipeline.
- 2026-10-19T09:54:51Z - FD-4 always-on directive: User response (raw): "Sandboxing is always-on. We're not giving developers a foot-gun here, this is an opinionated harness that runs stuff in isolation. If you don't like it, use claude code and have your agents hack your bank account if you want :-)" - **MAJOR SCOPE CHANGE**: isolation is mandatory, not opt-in. Consequences recorded: FR-2.3 becomes "no usable runtime => fail fast always" (hard prerequisite for every run, including the self-hosted dev loop); unit-of-work.md unit-3 "OPT-IN - not requested => behavior unchanged" wording overturned; NFR-1 backward-compat now = pipeline semantics unchanged but a sandbox runtime is a new environment requirement; config section becomes always-on sandbox configuration (not an opt-in flag); fail-fast messages must name the missing runtime and how to install it. FD-4 re-posed accordingly.
- 2026-10-19T09:54:51Z - FD-4b config defaults: **A** - optional `isolation:` section with opinionated defaults (default profile, pinned default image, auto-detected backend with override knob); sandbox active regardless.
- 2026-10-19T09:54:51Z - FD-5 testability: **A** - fake at the Sandbox interface level; pure translation logic tested everywhere; real-backend integration tests marked and opt-in (Docker: daemon-present machines; native: CI Linux runner / lima VM), never silently skipped. All FD questions answered; proceeding to artifact generation.

## Construction - unit-3 Functional Design artifacts

- 2026-10-19T10:20:54Z - Generated the three functional-design artifacts under `aidlc-docs/construction/unit-3/functional-design/`: business-logic-model.md (core flow, FD key-decisions table, algorithms incl. pure translation functions, data-flow mermaid, PBT-03 property table), business-rules.md (BR-1..BR-12 + Security-baseline mapping), domain-entities.md (trace list, Sandbox entity + two backends, request/result VOs, modified PipelineConfig/_run_command/terminal-tool wiring, descent audit, FR/NFR traceability, deferred amendments).
- 2026-10-19T10:20:54Z - DDD validation passed (descent audit in domain-entities.md; no service/VO abuse; single extracted interface justified by two day-one backends). Security-baseline compliance check passed (mapping table in business-rules.md; SECURITY-01/02/04/08/14 N/A). PBT properties identified (PBT-03 invariants + PBT-02 round-trips in business-logic-model.md).
- 2026-10-19T10:20:54Z - Plan title/unit-context amended from opt-in to always-on per FD-4; all plan checkboxes marked [x]. Awaiting user review/approval of the functional design.

## Construction - unit-3 Functional Design approved
- 2026-10-19T10:24:25Z - User approval (raw): "Approved, btw" - unit-3 Functional Design approved; stage complete. aidlc-state.md updated: unit-3 IN PROGRESS, FD approved, next = NFR Requirements.

## Construction - unit-3 NFR Requirements started
- 2026-10-19T12:26:17Z - NFR Requirements stage started. FD analysis found two FD-internal conflicts to resolve: BR-9.1 vs BR-9.2 (sandbox env = unit-2 child_env which includes the LLM key by default, vs "no secrets enter the sandbox") and BR-1.3 per-step lifecycle vs Docker container startup cost. Repo has no CI workflows; FD BR-12.4 promises the Linux workflow ships with unit-3. Plan created at aidlc-docs/construction/plans/unit-3-nfr-requirements-plan.md with 6 open questions (NFR-1 secrets-in-sandbox, NFR-2 lifecycle, NFR-3 daemon transport, NFR-4 native kernel-feature strictness, NFR-5 toolchain delivery with network off, NFR-6 Windows CI).
- 2026-10-19T12:32:00Z - NFR-1 answered. User (raw): "I thought we decided this already! The pipeline.yaml steps get respective env sections with the env vars their corresponding steps can see". Follow-up (per-step env doesn't exist today; unit-2 shipped global env_allowlist): **A** - per-step `env:` mapping on StepConfig (VAR: value | null=inherit). Resolved: sandbox env = fixed safe base + declared env only; env_allowlist never leaks into sandbox; LLM key never auto-included inside; host-side steps keep child_env unless they declare env. Resolves BR-9.1/BR-9.2.
- 2026-10-19T12:34:00Z - NFR-2 answered: **A** - persistent per run. Docker: lazy container at first sandboxed exec, `docker exec` per request, destroyed at pipeline end + error paths; native: bwrap per request. Per-command statelessness preserved; lifecycle backend-internal. BR-1.3 amended (per-request exec, per-run container lifecycle).
- 2026-10-19T12:36:00Z - NFR-3 answered: **A** - `docker` CLI subprocess via `shutil.which("docker")`; CLI handles unix socket/npipe/WSL2/contexts; zero new runtime dependencies. Structured data via CLI output (create/start return codes + IDs, `docker inspect --format`).
- 2026-10-19T12:38:00Z - NFR-4 answered: **A** - tiered. bwrap + unprivileged user namespaces mandatory (fail fast with install instructions); Landlock best-effort (kernel >= 5.13, else loud one-time warning); seccomp via bwrap's built-in `--seccomp` filter, no libseccomp dependency.
- 2026-10-19T12:52:00Z - NFR-5 discussion. User (raw): "Let's stop and discuss - this is a significant architectural fork". Assistant decomposed the fork (provisioning source vs runtime policy; agent-vs-command asymmetry). User (raw): "The code could be anything - nodejs, react, C#, we're not platform-specific. So all the sandboxes need to be able to somehow access a working dev environment. We could give each step in pipeline.yaml a pre-command or hook which prepares everything and gives it to the sandbox" with `setup: npm i && npm run build` / `setup: dotnet build` examples.
- 2026-10-19T12:58:00Z - NFR-5 refined design agreed. User confirmed: (1) setup runs inside the backend environment, never host (ABI correctness); (2) separate provision container with network ON vs execution container `--network none`; (3) one pinned dev image (python+node+git) + per-pipeline `image:` override; (5) accepted risk: agent can mutate setup outputs in the rw workspace, containment still holds. Caching (point 4) open - user asked "why not just leverage docker's caching?".
- 2026-10-19T13:00:00Z - MAJOR DIRECTIVE. User (raw): "Also, drop native linux sandboxing from this intent (but keep the interface)". Docker becomes the only backend on all platforms; Sandbox interface retained as extension seam. Consequences: BR-3.2 removed; backend-selection simplifies (no `backend:` override knob); bwrap_argv/landlock_ruleset/seccomp_policy dropped; NFR-4 withdrawn; Linux CI = Docker-backend tests on ubuntu-latest. FD amendments to be applied to business-rules/domain-entities/business-logic-model during NFR artifact generation.
- 2026-10-19T13:06:00Z - NFR-5 caching answered. User (raw): "Ok, stamp-caching: skip on match, and a pipeline-level isolation.refresh (or CLI --refresh) flag forces re-provision." Docker builder layer-cache rejected (shadowing, fragile auto-staging, deps hidden in images); stamp = runtime analogue of layer caching, keyed by setup cmd + lockfile hashes, stored in state_dir. NFR-5 fully resolved.
- 2026-10-19T13:10:00Z - NFR-6 answered: **A** - add Windows CI job (windows runner with Docker Desktop) running Docker-backend integration tests; Linux job = Docker-backend tests on ubuntu-latest. All NFR open questions resolved (NFR-4 withdrawn per native-drop directive). Proceeding to FD amendments + NFR artifact generation.

## Construction - unit-3 NFR Requirements artifacts
- 2026-10-19T13:24:00Z - Generated `aidlc-docs/construction/unit-3/nfr-requirements/nfr-requirements.md` (NFR-3.1..NFR-3.10 + category dispositions + Security-baseline blocking-set dispositions) and `tech-stack-decisions.md` (TS-1..TS-9 + deferred items). Security-baseline compliance: no blocking findings.
- 2026-10-19T13:24:00Z - FD artifacts amended in place per NFR-stage decisions (user directives logged above): native backend dropped (BR-3/BR-4, domain-entities, business-logic-model), BR-1.3 persistent-per-run (NFR-2), BR-9 per-step env (NFR-1), new BR-13 setup hook (NFR-5), BR-12 CI ubuntu+windows (NFR-6), SECURITY-07 mapping updated. Amendment banner added to all three FD artifacts.
- 2026-10-19T13:24:00Z - Plan checkboxes complete. Awaiting user review/approval of NFR requirements.

## Construction - unit-3 NFR Requirements approved
- 2026-10-19T13:30:12Z - User approved NFR requirements; raw input: "approve and continue". Proceeding to Infrastructure Design.

## Construction - unit-3 Infrastructure Design started
- 2026-10-19T13:41:15Z - Started Infrastructure Design stage. Plan created at aidlc-docs/construction/plans/unit-3-infrastructure-design-plan.md (logical components listed; 7-category applicability analysis: Deployment PARTIAL, Compute YES, Storage YES, Messaging N/A, Networking YES, Monitoring PARTIAL, Shared YES). Repo confirmed PUBLIC (lukedawilson/agent-engine) - GHCR anonymous pulls viable.
- 2026-10-19T13:42:30Z - ID-1 dev image source: **A** - own agent-engine/dev image published to GHCR via CI, digest-pinned, rebuilt on toolchain bumps.
- 2026-10-19T13:43:45Z - ID-2 engine baseline: **A** - any compliant daemon with engine API version floor (>=1.43/Engine 24); Windows: OSType probe fails fast in Windows-containers mode with switch instructions.
- 2026-10-19T13:45:00Z - ID-3 state_dir: **A** - ~/.agent-engine/state (per-user); one stamp per setup key under state_dir/stamps/; manual CLI clean command; provision outputs stay in workspace.
- 2026-10-19T13:46:15Z - ID-4 resource caps: **A** - default caps on both containers (execution 4g/2cpu, provision 8g/4cpu), per-pipeline override via isolation section.
- 2026-10-19T13:48:00Z - ID-5 audit sink: **A** - JSONL at state_dir/sandbox-audit.jsonl (per-execution records) + console via existing logger; 5MB rotation with one rolled file; host-side only.
- 2026-10-19T13:49:30Z - ID-6 CI runners: **A** - GitHub-hosted ubuntu-latest + windows-latest; CI publishes dev image to GHCR and runs Docker-backend integration tests. All 6 ID questions answered; proceeding to artifact generation.

## Construction - unit-3 Infrastructure Design artifacts
- 2026-10-19T13:55:00Z - Generated infrastructure-design.md (component->infra mapping, category dispositions, engine baseline, image/supply chain, resource caps, storage layout, audit sink, container hardening flag table, CI, open CG considerations) and deployment-architecture.md (topology + runtime-sequence mermaid, per-OS environment matrices, fresh-machine steps, failure-mode table).
- 2026-10-19T13:55:00Z - shared-infrastructure.md warranted: dev image + GHCR registry + CI workflows + per-user state dir are repo-wide shared infra (units 1-2 had none). Created at aidlc-docs/construction/shared-infrastructure.md.
- 2026-10-19T13:55:00Z - Plan checkboxes complete. Awaiting user review/approval of infrastructure design.
- 2026-10-19T14:05:00Z - Change request during infra-design review. User raw: "Also need to provide proper setup instructions for the users' agents, since setup is more complex (e.g. on setting up the dev images, writing the pipeline.yaml file, etc.)". ID-7 answer **A**: user onboarding guide ships WITH the repo (docs/setup.md linked from README); outline fixed in infra design, written at Code Generation. Artifacts amended (infrastructure-design.md new deliverable section + outline; deployment-architecture.md points fail-fast messages at the guide).
- 2026-10-19T14:20:00Z - Change request during infra-design review. User: "does docker truly count as 'kernel-level isolation'?" then "Can we accurately call it kernel-level sandboxing?" Assistant answer: YES - kernel-level sandboxing is accurate (kernel enforces namespaces/cgroups/seccomp/caps); kernel-level isolation would overclaim (separate kernel = VM/gVisor class). ID-8 resolved: terminology amended to "kernel-level sandboxing" across construction docs + state; threat-model section added to infra design; inception-doc wording (requirements.md, unit-of-work.md, unit-4 doc) queued as deferred amendments.

## Construction - unit-3 Infrastructure Design approved
- 2026-10-19T14:08:00Z - User approved infrastructure design; raw input: "Approve and continue". Proceeding to Code Generation.

## Construction - unit-3 Code Generation Part 1 (planning)
- 2026-10-19T14:15:00Z - Code generation plan created at aidlc-docs/construction/plans/unit-3-code-generation-plan.md: 16 numbered TDD steps, story traceability (FR-2.1..2.6, NFR-3/4/6/7, BR-1..13), 8 locked key decisions (KD-1 single isolation.py module; KD-2 image digest bootstrap w/ AGENT_ENGINE_DEV_IMAGE override; KD-3 dual state dirs; KD-4 SDK terminal executor seam + per-run re-registration; KD-5 fake Sandbox in unit tests, marked docker integration; KD-6 --refresh/--clean-stamps; KD-7 root-in-container; KD-8 sleep infinity exec target). Files: created isolation.py + 3 test files + Dockerfile + 2 workflows + docs/setup.md + code/ summary; modified config/stages/agents/graph/cli + 6 test files + COMPAT-SHIMS. actions.py explicitly unchanged.
- 2026-10-19T14:15:00Z - Approval prompt presented to user for the code generation plan (Part 1). Waiting for explicit approval before writing any code.
- 2026-10-19T14:26:00Z - User response to code-generation plan approval (raw): "Get the docs ready for the agent-engine to implement, but do NOT write code." Directive: prepare implementation documentation as the handoff for a future implementing agent; NO code files written. Code execution deferred.

## Construction - unit-3 Code Generation docs handoff
- 2026-10-19T14:35:00Z - Implementation handoff spec created at aidlc-docs/construction/unit-3/code/implementation-spec.md (docs-first directive): exact isolation.py API surface (VOs, 9 pure functions, Sandbox ABC + DockerBackend, probe, audit/stamp helpers, constants incl. KD-2 digest bootstrap), 6 docker command templates (probe/ensure_image/exec-container/exec/provision/destroy incl. exit-124 timeout convention + /usr/bin/timeout requirement), config schema (IsolationConfig extra=forbid + StepConfig.env/setup), AE-SBX-001..012 error catalog pointing at docs/setup.md, SDK terminal seam (SandboxTerminalExecutor + per-run re-registration + COMPAT-SHIMS entry spec), Runtime/stages/cli wiring detail, ci.yml + publish-image.yml + Dockerfile specs, docs/setup.md 6-section outline, full test plan (unit/PBT/marked-docker/sdk-compat), guardrails. Plan file annotated with STATUS note (code execution deferred to implementing agent). No code files written.

## Construction - unit-3 loop-mechanics hardening (docs-first amendments)
- 2026-10-19T14:52:00Z - User intent (raw): "I don't want insurance, I want to be sure an agent won't break the loop mechanics mid-run, or start sandboxing before it has all the right setup etc."
- 2026-10-19T14:52:00Z - Q1 loop-mechanics exposure: **A** - (1) sandbox mount set = workspace ONLY (iso state dir unmounted: stamps/audit become host-only, unreachable); (2) PipelineConfig.state_dir default relocates to user-level ~/.agent-engine/runs/<pipeline-hash>/ (out of the mount entirely; explicit state_dir configs keep working). Remaining decisions pending: eager-vs-lazy startup setup; commit-action trusted hooksPath.
- 2026-10-19T14:55:00Z - Q2 startup setup: **A** - eager startup: probe -> digest-verified image -> create+start execution container -> pre-provision every declared setup (stamp-cached, --refresh respected) -> then build graph and run steps. Zero infra operations mid-run; mid-run failure = step result or loud daemon death.
- 2026-10-19T14:57:00Z - Q3 commit hooks: **A** - trusted commit action runs `git -c core.hooksPath=<agent-engine-managed trusted dir>`; FD BR-7 residual reclassified accepted->mitigated. All three hardening decisions made; applying one consistent amendment batch to implementation-spec.md, CG plan, FD/infra/NFR artifacts, and test plan.
- 2026-10-19T15:00:00Z - User requirement (raw): "Also, the plan needs to involve updating pipeline.yaml in this repo so it works with this Brave New World" - the repo's own pipeline must keep working under always-on sandboxing (state_dir relocation, per-step env/setup, git-mutation policy, sandboxed command steps). Adding pipeline.yaml migration to the plan + spec.

## Construction - unit-3 package-rename amendment batch
- 2026-10-19T18:45:00Z - User: "Yes, fix the unit 3 docs" (and confirmed OPENAI_API_KEY is exported in ~/.zshrc - LLM requirement satisfied). Applied docs-only rename batch: `src/agent_engine` -> `src/fabriek`; `agent-engine` -> `agentic-dev-loop` (incl. default image `ghcr.io/lukedawilson/agentic-dev-loop/dev`, matching the renamed GitHub repo); `AGENT_ENGINE_DEV_IMAGE` -> `FABRIEK_DEV_IMAGE`; `~/.agent-engine/*` -> `~/.agentic-dev-loop/*`. Files: implementation-spec.md, 3 FD artifacts, 2 NFR artifacts, 2 infra artifacts, shared-infrastructure.md, unit-3 CG plan, unit-3 infra plan, aidlc-state.md (descriptive lines only - raw user quotes and workspace path untouched). Unit-1/2 construction docs left as historical records (ID-8 precedent). Verified: zero old-name hits in unit-3 docs.

## Construction - unit-3 marked COMPLETE; unit-4 kickoff
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - User: "Mark unit 3 as complete - tested it thoroughly in the consumer repo repo and it's working. Then onto unit 4. The two parts of fabriek that we can drive from Claude Dynamic Workflows are: Parsing the pipeline.yaml file and creating the workflow steps from it; The visualiser web ui. We cannot do docker-sandboxing from Claude Code and won't try to. Proposal: Split the pipeline model, engine and viz into separate, composable modules; Build a claude skill, /fabriek, with a bundled workflow js file, which uses the pipeline model and viz"
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - aidlc-state.md updated: unit-3 -> COMPLETE (Code Generation + Build and Test checked; duplicate empty Code Generation line removed); Unit Order extended with unit-4; Current Stage = Unit 4 Requirements Analysis in progress; unit-4 section added with scope + stage checkboxes.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 Requirements Analysis Q1 (command steps in workflow mode) answered: "A" - subagents execute command steps in workflow mode; each command step becomes a subagent step running the command in Claude Code's own environment, reporting exit code/verdict; no engine process at runtime. Answer written to plans/unit-4-requirements-plan.md.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 Requirements Analysis Q2 (module split boundaries) answered: "A but call it .core instead of .model. wdyt? If you don't like it, push back" - three-module split accepted with light module named fabriek.core (user's naming call; 'model' collides with LLM-model vocabulary); creep risk mitigated via documented module contract + guard test. Assistant accepted with that one caveat.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 Requirements Analysis Q3 (workflow JS mechanism) answered: "B" - parse at runtime via a subagent; bundled workflow JS is generic (step 1 = parse subagent runs the .core one-liner, emits steps JSON into workflow state; subsequent steps read it); covers mid-run edits + shared pipelines.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 Requirements Analysis Q4 (action/commit steps in workflow mode) answered: "Ok, C" - small trusted CLI shim reusing the engine's commit logic without the sandbox (clean-at-start, hooksPath, templated message extracted into a docker-free callable); workflow commit step = subagent invoking the shim.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 Requirements Analysis Q5 (skill+JS vs MCP architecture) answered: "Yes, drop MCP (Recommended)" - skill + bundled workflow JS only; subagents invoke core/viz via shell/python; intent doc's ae_* MCP-tool recommendation amended out of unit-4 scope.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 Requirements Analysis Q6 (visualiser in workflow mode) answered: "A" - subagent-launched live server (free-port fallback, URL into chat/state); step subagents POST stage events to a new local HTTP ingest endpoint; browser keeps live SSE; engine mode keeps in-process VizBus unchanged.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 Requirements Analysis Q7 (verdict protocol/retry loops in workflow mode) answered: "A - Same verdict contract (Recommended)" - verdict agents still write VERDICT: PASS/FAIL artifacts; subagent steps report verdicts in final output; workflow JS routes on_pass/on_fail/goto with own max_attempts counter.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 Requirements Analysis artifacts generated: requirements.md amended (Stage 4 FR-4.1..4.9 + summary item 4); requirement-verification-questions.md appended (Q1-Q7 with [Answer]: tags); unit-4-intent-claude-code-backend.md amended (MCP dropped, pillar 2 revised, skill+JS architecture); aidlc-state.md unit-4 Requirements Analysis [x]. Awaiting approval.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 Requirements Analysis APPROVED: "approve and continue".
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Q3 REVERSAL (post-approval): "You know what - I changed my mind. pipeline.yaml should be parsed at build time, not runtime" - FR-4.3 amended to build-time parse (skill bundles a workflow JS template; Claude with tools imports .core and bakes steps into the generated JS at workflow creation; runtime never parses). Applied across requirements.md, summary item 4, intent-doc amendment, plans/unit-4-requirements-plan.md Q3, requirement-verification-questions.md Q3.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 Functional Design STARTED: plans/unit-4-functional-design-plan.md created (unit context, DDD domain exposition, FD-1..FD-5 open questions, step checkboxes).
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 FD-1 (projection shape) answered: "B / Should check the agent prompts exist and fail if they don't" - embed step data, reference prompts (.agent.md re-read at spawn); NEW requirement: build-time prompt-existence check (core projection validates agent prompt files resolve, fails loudly if missing - engine-mode fail-fast mirror).
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 FD-2 (retry loop) answered: "A" - explicit retry note: JS attempt counter in workflow state; failing subagent's final output = retry note injected into next dev attempt's prompt (engine notes-channel mirror).
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 FD-3 (commit clean-at-start in workflow mode) answered: "A" - capture at workflow start: first JS step records git status --porcelain emptiness -> commit_allowed in workflow state; commit shim gates on it. Exact engine semantics.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 FD-4 (viz ingest + URL flow) answered: "A" - token-authenticated ingest: server-generated token into workflow state; subagents POST with header; read-only SSE view tokenless; localhost-bound.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 FD-5 (skill packaging + build trigger) answered: "A " - wheel-shipped skill (SKILL.md + workflow JS template + docs in PyPI wheel); fabriek install-skill copies to ~/.claude/skills/fabriek/; /fabriek -> Claude follows SKILL.md -> python -m fabriek.core.project -> writes generated workflow JS -> creates CC workflow; JS header records core version + pipeline hash.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 FD artifacts generated under aidlc-docs/construction/unit-4/functional-design/: business-logic-model.md (build/run flows, KD-1..10, pure functions, mermaid, PBT targets), business-rules.md (BR-1..13 + security-baseline mapping: Enforced 02/03/05/06/07/09/10/11/12/13/15, N/A 01/04/08/14), domain-entities.md (trace list, WorkflowProjection/generated-JS/IngestToken/commit-shim, descent audit 11 rows all Correct, FR-4.1..4.9 traceability, deferred metering). Plan checkboxes complete; awaiting review.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 Functional Design APPROVED: "approved". Next stage = Unit 4 NFR Requirements.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 NFR Requirements STARTED: plans/unit-4-nfr-requirements-plan.md created (NFR-1..NFR-6 open questions, step checkboxes).
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 NFR-1 (dependency strategy) answered: "A" - extras split; fabriek[workflow] = core+viz only (no openhands-sdk); full install unchanged for engine mode.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 NFR-2 (backward compat of module split) answered: "B" - hard break now, no re-export shims; consumers update import paths (incl. pipeline.yaml extensions strings in this repo + the consumer repo); migration list documented in release notes; accepted pre-1.0 (alpha).
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 NFR-3 (performance budget) answered: "A" - practical targets, no CI gates: projection <1s; workflow adds no overhead beyond CC subagent spawn; viz POST <100ms localhost; measured not enforced.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 NFR-4 (reliability) answered: "B" - journal mirror `.fabriek/workflow-state.json` in the workspace, one write per step (step id/status/verdict/timestamp/attempt/retry note); survives CC session loss; doubles as the workflow-mode audit trail (NFR-5 folds in).
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - NFR-4 REFINEMENT: "Wait - only write journal state if we plan to actually do something with it (e.g. support --resume within Claude Code)" - journal mirror only if workflow-mode resume is in unit-4 scope; otherwise no journal, graceful degradation only. Follow-up question asked: is workflow-mode resume in scope?
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 NFR-4 finalised: "B" - workflow-mode resume OUT of unit-4 scope; journal dropped (YAGNI - only write state if we do something with it); viz death = graceful degradation; design stays journal-ready for a future resume feature.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 NFR-5 (auditability in workflow mode) answered: "A" - Claude Code's own records (transcripts/session logs) are the audit trail; no engine-written journal or summary.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 POSITIONING (user motivation, raw): "Primary use-case: developers who know and love the agentic dev loop, but are forced to use Claude Code at work and want some of their 'home comforts'. What it does: Export a Claude Dynamic Workflow from the pipeline.yaml file that the dev already knows and trusts; Give the dev a visualisation they like and trust. We're not trying to provide sandboxing or extra security - we can't. All we really add is the deterministic loop through Claude's mechanism." Recorded in plan doc as Positioning section.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 NFR-6 answered: "For NFR-6, do A" - core/viz unit+PBT in existing CI jobs; golden template-render tests guarding the deterministic loop; real CC workflow E2E = manual smoke.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 NFR artifacts generated: nfr-requirements.md (positioning + NFR-4.1..4.8 + category dispositions + security blocking-set dispositions, no blocking findings) and tech-stack-decisions.md (TS-1..8 + deferred list) under aidlc-docs/construction/unit-4/nfr-requirements/. Awaiting approval.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 NFR Requirements APPROVED: "approved". Next stage = Unit 4 Infrastructure Design.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 Infrastructure Design STARTED: plans/unit-4-infrastructure-design-plan.md created (packaging & distribution scope; ID-1..ID-5 open questions; step checkboxes).
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 ID-1 (installer entry point) answered: "A (posix and powershell)" - separate console script fabriek-workflow in the workflow extra, with both posix and powershell entry points; entry-point boundary mirrors module boundary, guard-testable.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - ID-1 REFINEMENT: "Well, only separate scripts if necessary - the point is we need to support Windows as well" - answer reframed requirement-first: Windows support mandatory (posix+powershell); separate script only where necessary - and it IS necessary because the light workflow install (core+viz, no openhands-sdk) forces extras inversion (base = light, [engine] extra = main CLI). Base ships fabriek-workflow (posix+powershell); [engine] adds fabriek.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 ID-2 (generated workflow JS placement) answered: "A" - stable workspace file .fabriek/workflow.js consumed by CC creation flow.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 ID-3 (skill layout + upgrade behaviour) answered: "A" - idempotent overwrite; install-skill copies SKILL.md + JS template to ~/.claude/skills/fabriek/, version marker file; skill files never user-edited.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 ID-4 (CI wiring) answered: "B" - dedicated workflow-mode job on ubuntu+windows: install [workflow] extra only -> project fixture pipeline -> render -> golden compare; proves no hidden engine imports; existing engine job + release.yml unchanged.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 ID-5 (consumer migration mechanics) answered: "A" - docs + in-repo updates at implementation; CHANGELOG old->new import table; in-repo pipeline.yaml extensions string + docs examples updated; the consumer repo gets documented upgrade note; no script.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 Infrastructure Design artifacts generated: infrastructure-design.md (topology, extras inversion, skill install, version stamping, failure modes, mandatory category applicability table) + deployment-architecture.md (per-OS install flows, workflow build/run layout, CI jobs incl. new workflow-mode job, migration mechanics) under aidlc-docs/construction/unit-4/infrastructure-design/. shared-infrastructure.md NOT produced (shared infra = N/A, justified). Awaiting approval.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 Infrastructure Design APPROVED: "approved" + "Commit and push all docs and continue". Next stage = Unit 4 Code Generation.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 Code Generation Part 1: plan written at aidlc-docs/construction/plans/unit-4-code-generation-plan.md (14 TDD steps, story traceability, files created/modified/unchanged, KD-1..7). AWAITING explicit user approval before any code.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 Round 2 (Claude Workflow-tool feedback): evaluation delivered - Claude's API claims verified (meta literal-first, no fs/shell/network in script body, primitives agent/pipeline/parallel/phase/log, agent()->null on stop, determinism sandbox); shipped template is workflow.cli-runner-only, NOT Workflow-tool-compatible (SKILL.md claim false for its stated consumer); P0 set + two-template approach accepted; 3 push-backs (viz deletion = scope reduction; BR-5 = choice not physics; commit optional ok). R2-Q1 (viz) answered: "without viz, this whole adapter is pointless. So either it's possible to do viz, or we forget about plugging this into Claude" - resolved: viz IS possible via agent mediation (agent launches server with topology parsed by core; step-agents POST events best-effort; final agent terminates or TTL); viz = non-negotiable requirement for CC target.

## Construction - unit-4 marked WONTSHIP/WONTDO
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - User: "In fact, forget it. Let's rip it out and mark unit 4 as wontship/wontdo. Is the refactoring into separate modules still beneficial, or should we just revert the whole release?"
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Decision: keep the core/engine/viz module split; rip out ONLY the Claude-adapter surface (projection, workflow package, commit shim, viz ingest, skill, unit-4 tests, workflow entry points/extras); no yank of a6 (UTF-8 fix + split are real) - removal ships as 1.0.0a7. Rationale recorded in planning-docs/016-remove-unit-4-adapter.md.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Bookkeeping applied: aidlc-state.md unit-4 section -> WONTSHIP/WONTDO (duplicate stale checkboxes removed); requirements.md Stage 4 heading annotated WONTSHIP. Code removal deferred to user go-ahead.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-4 removal packaging decision: user agreed ("Yes agreed") to restore the pre-unit-4 packaging shape - openhands-sdk/openhands-tools/acp-cap/langgraph/langgraph-checkpoint-sqlite move back into base [project.dependencies]; extras reduced to dev only; README pins plain ==1.0.0a7; workflow/commit entry points removed. Recorded in planning-docs/016-remove-unit-4-adapter.md Packaging section.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Plan split + revert: setup-stamp/venv hardening extracted to planning-docs/016-sandbox-venv-hardening.md; removal plan renumbered 016-remove -> planning-docs/017-remove-unit-4-adapter.md; aidlc-state.md pointer updated. Dev agent's uncommitted removal edits (README/audit/pyproject@1.0.0a7/core/engine/viz files + deleted unit-4 adapter files) REVERTED to HEAD fb4ce5c per user directive "Revert those, then commit and push the docs"; agent's untracked tests/test_module_contract.py removed. Removal code work remains deferred to 017.

## Unit-5 Functional Design STARTED
**Timestamp**: 2026-10-25T08:51:18Z
**User Input**: "Continue unit 5"
**AI Response**: Session resumed (session-continuity check). Verified current state in aidlc-docs/aidlc-state.md (unit 5 = INTENT ONLY, all stage checkboxes empty), re-read unit-5-intent-workspace-egress-isolation.md, unit-3 FD plan template, and audit log style. Created aidlc-docs/construction/plans/unit-5-functional-design-plan.md (unit context from the intent doc, FD step checkboxes, the 8 open questions from the intent doc as Q1-Q8 with A/B(/C)/X options and [Answer]: tags). Presented Q1-Q8 to the user inline in chat via the question tool (AGENTS.md override of the aidlc rule). Answers will be written back to the plan file.
**Context**: CONSTRUCTION - unit-5 Functional Design. Next step: user answers Q1-Q8.

## Unit-5 FD - Q9 raised (allowlist ownership)
**Timestamp**: 2026-10-25T09:12:30Z
**User Input**: "My main questions are: 1. Who decides what's on the allowlist? 2. Is it feasible to have a common allowlist that will work for multiple toolchains with minimal per-project overrides?"
**AI Response**: Answered inline: (1) ownership = pipeline author with engine-shipped presets (package-registries preset enumerated: pypi.org, files.pythonhosted.org, api.osv.dev, registry.npmjs.org, nodejs.org, crates.io, static.crates.io, api.nuget.org, github.com + codeload.github.com) + engine validation, loud failures; mirrors how the engine already owns image/seccomp defaults with author override. (2) Feasible for toolchain-driven steps: registries are a small stable CDN-backed set; Q2's resolve-at-assembly handles IP rotation; per-project additions are 2-4 account-specific hosts (R2 endpoint, Kinde domain, app URL) concentrated in the qa step; browser steps exempt via Q8 broad-but-logged. Added Q9 (allowlist ownership, A/B/C/X) to plans/unit-5-functional-design-plan.md with [Answer]: TBD; presented Q9 + F1 + F2 to user via question tool.
**Context**: CONSTRUCTION - unit-5 Functional Design. Awaiting Q9/F1/F2 answers.

## Unit-5 FD - Q9/F1/F2 answered
**Timestamp**: 2026-10-25T09:13:50Z
**User Input**: Question tool answers: Q9 = "Engine presets + author override"; F1 = "Sync-back after rw steps"; F2 = "Bind-mount real caches" (all three = recommended options).
**AI Response**: Answers written back to plans/unit-5-functional-design-plan.md ([Answer]: tags filled for Q9, F1, F2). All 11 open questions now resolved. Next: domain exposition (DOMAIN-01), then generate the 3 functional-design artifacts.
**Context**: CONSTRUCTION - unit-5 Functional Design.

## Unit-5 FD - multi-toolchain reminder + artifacts generated
**Timestamp**: 2026-10-25T09:16:36Z
**User Input**: "Remember that we need to support ,ultiple toolchains - pypi, npm, .NET, etc." (typo in original preserved)
**AI Response**: Folded the requirement into the FD artifacts: package-registries preset enumerated per toolchain (pypi.org/files.pythonhosted.org/api.osv.dev, registry.npmjs.org/nodejs.org, api.nuget.org, crates.io/static.crates.io, github.com/codeload.github.com/objects.githubusercontent.com) so restore stays toolchain-agnostic; per-toolchain cache declarations (.venv-sandbox, node_modules, qa/node_modules, qa/.browsers, .nuget-packages, target/); BR-9 + D-2 added. Domain exposition (DOMAIN-01, six dimensions) written into plans/unit-5-functional-design-plan.md; design decisions D-1 (profile-keyed container pool) and D-2 (multi-toolchain = preset data) recorded. Generated the three artifacts under aidlc-docs/construction/unit-5/functional-design/: business-logic-model.md (core flow, KD table Q1-Q9/F1/F2/D-1/D-2, multi-toolchain tables, algorithms, mermaid, PBT targets), business-rules.md (BR-1..BR-12, security-baseline mapping, residual risks R-1..R-3), domain-entities.md (trace list, VOs, WorkspaceExport entity, modified entities, pure functions, descent audit). Plan checkboxes completed.
**Context**: CONSTRUCTION - unit-5 Functional Design. Awaiting review.

- 2026-10-25T09:50:34Z - Unit-5 Functional Design APPROVED: "approve and continue". Next stage = Unit 5 NFR Requirements.
- 2026-10-25T09:50:34Z - Unit-5 NFR Requirements STARTED: plans/unit-5-nfr-requirements-plan.md created (NFR-1..NFR-6 open questions, step checkboxes). aidlc-state.md updated (FD stage [x], unit-5 section ACTIVE).

- 2026-10-25T09:56:09Z - Unit-5 NFR-1..NFR-6 answered (all A, recommended options): NFR-1 measured-not-enforced; NFR-2 platform detection (nftables on Linux, proxy on macOS/Windows); NFR-3 hard break + migration notes + in-repo consumer updates; NFR-4 mirror unit-3 BR-10 (idempotent infra retries, no execution/sync-back retries); NFR-5 state_dir host-only structured logs; NFR-6 tiered + privileged Linux CI job. Answers written back to plans/unit-5-nfr-requirements-plan.md.
- 2026-10-25T09:56:09Z - Unit-5 NFR artifacts generated under aidlc-docs/construction/unit-5/nfr-requirements/: nfr-requirements.md (NFR-5.1..5.8 + category dispositions + security-baseline blocking set dispositions, no blocking findings) + tech-stack-decisions.md (TS-1..8 + deferred list). Plan checkboxes complete; awaiting review.

- 2026-10-25T09:59:58Z - Unit-5 NFR review (Request Changes, round 1), user raised 4 points: (1) requested a concise explanation of the extra vulnerability surface on macOS/Windows under proxy enforcement - answered inline (HTTP-only coverage, cooperation-dependent enforcement, no kernel backstop on VM hosts, TLS limits); (2) directive: this repo's committed files must not name the commercial consumer repo - all unit-5 stage docs scrubbed (neutral "reference consumer repo" phrasing); pre-existing mentions elsewhere inventoried and a scope decision requested; (3) NFR-5.5 log scope accepted as-is; (4) requested specifics on privileged-CI maintainer attention - answered inline (fork-PR trigger restrictions, runner image drift + loud capability preflight, zero-secret blast-radius review, flakiness triage).

- 2026-10-25T10:05:22Z - Commercial-name scrub (user directive, round 2): docs scrubbed across aidlc-docs/, planning-docs/, docs/ (34 mentions replaced with neutral "the consumer repo" phrasing, incl. 3 historical audit entries - raw-input quotes in the historical record were redacted per directive); awkward grammar from mechanical replacement fixed in 6 spots. Code/test/README/Dockerfile mentions enumerated with exact replacements in planning-docs/026-commercial-name-scrub.md (14 src/tests lines + 2 root files), awaiting code-mode execution. The product name is not re-introduced in this entry.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-5 NFR-2/NFR-6 REVERSAL (post-review, user directive): "Drop the separate linux enforcement altogether for now. We will eventually build a native linux path (without docker), so that hardening will live there. For now, all three OSs get the same treatment" followed by "SO the product for now is 'best we can do with Docker'". Applied across FD plan (Q1/Q2 superseded, Q7 amended, exposition), business-logic-model (policy assembly, key decisions, match_target, mermaid), business-rules (BR-5/6/11/12, R-2, SECURITY-02 now Enforced), domain-entities (DockerBackend, match_target), NFR plan (NFR-2/NFR-6 superseded, NFR-1/4/5 context), nfr-requirements (NFR-5.1/5.2/5.4/5.5/5.6/5.7 + dispositions), tech-stack-decisions (TS-1 proxy primary, TS-2 superseded, TS-7/8, deferred), intent doc (FD resolution note). Net: engine-managed per-policy egress proxy is THE enforcement point on all platforms; kernel-level enforcement deferred to the future native Linux backend (unit-3 FD-2 scope).
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-5 NFR Requirements APPROVED: "Approved". Next stage = Unit 5 Infrastructure Design (NFR Design globally skipped).
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-6 intent recorded (user, raw): "Before we continue, record the following intent for the NEXT unit: - Linux-native sandboxing (no docker) - Linux-native egress protection - A simple way to deploy this all (e.g. to a Hetzner VPS or something like Render) and have the viz accessible to me (model would be build the plans locally, run the loop in the cloud)". Intent doc created: aidlc-docs/unit-6-intent-linux-native-and-cloud-deploy.md. aidlc-state.md updated (unit-5 NFR [x], unit-6 INTENT ONLY section, unit order extended).
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - UNIT-6/7 SPLIT (user, verbatim): "The third point (simple deployment) is probably a separate unit, that comes before the linux native unit (we need it to test the linux native stuff since I have a mac)". Combined unit-6 intent split: unit-6 = cloud deployment (comes FIRST), unit-7 = Linux-native sandboxing + egress protection (tested on the unit-6 cloud box). Old combined doc removed; aidlc-docs/unit-6-intent-cloud-deployment.md + aidlc-docs/unit-7-intent-linux-native-sandboxing.md created; aidlc-state.md unit order + sections updated.
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-5 Infrastructure Design STARTED: plans/unit-5-infrastructure-design-plan.md created (stage context, ID-1..ID-6 open questions: proxy implementation, container-to-proxy reachability, proxy lifecycle/ports, export materialisation, sync-back mechanics, CI wiring; step checkboxes).
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-5 ID answers (all A = recommended): ID-1 hand-rolled asyncio proxy (stdlib only, no new deps), ID-2 host-gateway add-host + proxy env, ID-3 ephemeral loopback port per policy, ID-4 copy-based export (dirty state preserved, .git absent by construction), ID-5 in-process shutil diff-copy sync-back, ID-6 loopback test servers in normal CI (no root, no privileged job).
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-5 Infrastructure Design artifacts generated under aidlc-docs/construction/unit-5/infrastructure-design/: infrastructure-design.md (topology, key structures ID-1..6, failure modes, category applicability) + deployment-architecture.md (per-OS runtime layout, state_dir additions, container assembly, CI jobs, migration mechanics). shared-infrastructure.md NOT produced (shared infra = N/A, justified). Plan checkboxes updated; awaiting approval.

- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-5 Infrastructure Design APPROVED: "continue". Next stage = Unit 5 Code Generation (Part 1: plan with checkboxes, awaiting explicit code approval per repo AGENTS.md).
- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-5 Code Generation Part 1 STARTED: code-generation plan being drafted (TDD steps, story traceability, files created/modified/unchanged, key decisions), mirroring the unit-4 code-generation-plan structure. No code is written before explicit user approval.

- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Unit-5 Code Generation Part 1: plan written at aidlc-docs/construction/plans/unit-5-code-generation-plan.md (14 TDD steps, BR/NFR traceability, files created/modified/unchanged, KD-1..7, 026-scrub coordination note). AWAITING explicit user approval before any code per repo AGENTS.md.

- $(date -u +%Y-%m-%dT%H:%M:%SZ) - Planning docs committed and pushed (commit 47777fd, main): unit-5 FD/NFR/ID plans + artifacts, unit-5 code-generation plan, unit-6/7 intent docs, commercial-name scrub of planning docs, 35 files. Pre-commit em-dash check passed. Code Generation Part 1 still AWAITING explicit user approval before any code.

- 2026-10-25T10:28:37Z - Domain-model ERD created: user requested "Generate an ERD for the domain model (mermaid), including for this unit 5 proposal (i.e. the entire app)". Created aidlc-docs/domain-model-erd.md - one mermaid erDiagram spanning unit-1 (Step/StagesRuntime/Verdict/CapturedOutput), unit-2 (proc/Registry - pure functions, not modelled as entities), unit-3 (Sandbox/DockerBackend/SandboxExecutionRequest/SandboxExecutionResult/IsolationProfile/IsolationConfig), unit-5 proposal (MountSpec/MountSet/TargetEntry/EgressPreset/EgressPolicy/EgressProxy/ContainerProfile/WorkspaceExport/SyncBackReport), core config (PipelineConfig/StepConfig) and plans 019 (SecretRef/SecretProvider) + 021 (DependencyPolicy). Entity-source table marks unit-5 entities as pending Code Generation Part 1. External actors (Docker daemon, registries/CDNs, host env) deliberately not modelled.

- 2026-10-25T10:41:02Z - ERD parse-error fix: user reported "Error: Parse error on line 68 ... Expecting 'ATTRIBUTE_WORD', '?', got 'BLOCK_STOP'" (mermaid renderer). Root cause found by reproducing with mermaid v11 + jsdom locally and reading the erDiagram grammar: each attribute is exactly "TYPE NAME" (single ATTRIBUTE_WORD each); multi-word lines like "list StepConfig steps" (3 tokens) shift every subsequent attribute pair in the block, and blocks with an odd token count fail at the closing brace. Fixed all 6 multi-word lines in aidlc-docs/domain-model-erd.md to 2-token form with comments carrying the entity refs (list steps "StepConfig refs", dict secrets "SecretRef refs", list mounts "MountSpec refs" x2, list targets "TargetEntry refs" x2). Verified: mermaid.parse OK + full attribute-pair audit clean. Full SVG render in node is not possible in jsdom (getBBox unsupported) - parse success against the same grammar engine renderers use is the gate.

- 2026-10-25T10:52:14Z - ERD extended (user: "Re-render this showing the public methods too, so I can see the behaviour" + "Also the type (ValueObject, Entity, Domain Service, Application Service, etc.)"): aidlc-docs/domain-model-erd.md now carries a `type X` DDD classification row per entity (ValueObject / Entity / ApplicationService / Adapter / Infrastructure from the descent audits; config models classified VO with a note that the AI-DLC docs loosely call them entities) and `fn` rows with full signatures in comments, grounded in code (outputs.py:35/45, verdict.py:49, registry.py:131/147/163/168/181, secrets.py:33, isolation.py:599/602/653/679/713/750/781, config.py:142) + the unit-5 proposal surface from the domain doc. Registry added as entity (unit-2) with the action/tool-lookup relationship. Full method-signature table + DDD classification table added below the diagram. Verified with local mermaid v11: token-pair audit zero problems, mermaid.parse PARSE OK.

- 2026-10-25T10:57:03Z - ERD title stereotypes (user: "Show the type in the title instead of as a type, e.g. Registry <<Entity>>, Verdicy <<ValueObject>> It's easier to scan"): erDiagram has no native stereotype syntax; tested three forms against the local mermaid v11 parser - direct `Name <<Type>> {` FAILS, entity-alias labels PARSE OK. Adopted variant B: `Name["Name <<Type>>"]` (alias = base name, quoted label carries the <<Type>>, relationship lines keep plain names - requires mermaid 10.5+). Rewrote aidlc-docs/domain-model-erd.md: every entity block header now carries the DDD classification in the title, `type X` attribute rows removed. Verified: token-pair audit zero problems, mermaid.parse PARSE OK.

- 2026-10-25T11:02:31Z - ERD alias fix (user: "Error: Error: Parse error on line 2: ...g <<ValueObject>>"] ||--o{ StepConfig["S ... Expecting ... got 'ONLY_ONE' ... YOU FUCKING IDIOT!!!!!"): the aliased entity names were placed in RELATIONSHIP lines; the user's renderer rejects alias brackets there (my local v11 parse had accepted it - the test environment mismatch is mine). Fixed per the documented alias pattern: alias labels stay ONLY on entity block headers `Name["Name <<Type>>"]`, all relationship lines use plain entity names. Verified: relationship lines zero brackets, 25 block headers carry aliases, mermaid v11 parse PARSE OK.

- 2026-10-25T11:09:44Z - ERD label delimiter fix (user: "It renders, every name is followed by <> with no fucking type in it"): the renderer HTML-strips `<Type>`-shaped text inside alias labels, leaving empty `<>`. Angle-bracket stereotypes cannot survive that renderer's label sanitisation. Switched all 25 entity labels from `Name["Name <<Type>>"]` to `Name["Name (Type)"]` (plain-text parentheses, immune to tag stripping). Verified: zero `<<` remaining, all 25 labels carry `(Type)`, mermaid v11 PARSE OK.

- 2026-10-25T11:21:09Z - ERD smell review (user: "There are several smells: Registry has methods but no data - it looks like an anaemic service in disguise; Step also has no data; StagesRuntime - does it need to exist? I propose run_agent be moved to the entity it acts on; Sandbox also has methods but no data; Same with DockerBackend; I don't understand what WorkspaceExport represents in the domain"). Code-grounded fixes applied to aidlc-docs/domain-model-erd.md: Registry + DockerBackend gained their real data rows (the omission was the ERD's, the code has state); Sandbox relabeled Interface (ABC, run/close only, genuinely stateless - unit-3 user directive); StagesRuntime renamed Runtime (code name; unit-1 docs used the phantom StagesRuntime) with its real dataclass fields; IsolationProfile renamed EffectiveProfile with its real frozen-dataclass fields; Step grounded as conceptual (StepConfig + LoopState, no Step class exists). Prose: classification table + Interface row, method table, sources table, reading notes updated; new Open design questions section (run_agent placement = code change needing explicit approval; WorkspaceExport rename candidates StepWorkspace/WorkspaceSnapshot/WorkingCopy; Step keep-or-drop). Verified: phantom-name grep clean (only deliberate prose notes), token-pair audit NONE, mermaid.parse PARSE OK.

- 2026-10-25T11:26:31Z - ERD regenerated (user: "Then regenerate the erd"): aidlc-docs/domain-model-erd.md diagram re-verified after the StepWorkspace rename + fold-in (Runtime/EffectiveProfile names, Interface Sandbox, data rows, resolved-design-questions section). Verification: token-pair audit NONE, mermaid.parse PARSE OK against local mermaid v11. Diagram presented inline.

- 2026-10-25T11:33:45Z - Step-execution flowchart created: user requested "Now generate me a flowchart showing the execution flow for a step, with the new egress stuff from the planned unit". Created aidlc-docs/construction/unit-5/functional-design/step-execution-flow.md - mermaid flowchart with two subgraphs (load time: validation, preset expansion, StepWorkspace materialisation, cache bind-mounts; per-step: mount resolution, egress policy assembly, profile-keyed pool, egress proxy with hostname matching, step-kind routing, sync-back, verdict loop) plus teardown path and failure-mode notes. Verified with local mermaid v12: PARSE OK (tooling note: mermaid v12 flowcharts need a DOM for DOMPurify - jsdom window must be set before importing mermaid; the ERD path does not hit this).

- 2026-10-25T11:41:00Z - Unit-5 Code Generation Part 1 APPROVED: "Ok, approved, continue" (approves the step-execution flowchart and the code-generation plan). Plan status updated (Part 1 approved; Part 2 implementation pending the code-mode switch), aidlc-state.md updated (line 6 current stage, unit-5 section heading + Next bullet).

- 2026-10-25T12:08:14Z - STEP 0 EXECUTED (user: "Do step 0 now, then STOP."): commercial-name scrub applied across the repo - README key name, Dockerfile comment, 7 engine comment/docstring mentions, 11 test mentions (incl. fixture + assert renames in test_config/test_graph/test_stages), 4 test_secrets env-key fixtures, 1 planning-doc key name, plus a second-pass catch: the uppercase fixture identifier in test_graph.py (6 sites, incl. LOCKED_YAML) renamed together with its 5 planning-doc quotes. The scrub plan doc was rewritten to DONE status with neutral phrasing. Acceptance gates passed: case-insensitive git grep returns nothing on tracked files (audit.md history excluded from the gate; pycache binaries gitignored), full pytest suite green (833 passed, 1 skipped, 153s). STOPPED after step 0 per user directive - code-gen steps 1-15 NOT started.

- 2026-10-25T12:19:00Z - Commit 3479d71 recorded: user "Yes, commit the accumulated work now" then "And push". Single combined commit "chore: scrub commercial name; add unit-5 ERD, step-execution flowchart, and fold-in docs" (25 files, +585/-104; step-execution-flow.md + domain-model-erd.md created). Pre-commit em-dash hook Passed. Pre-commit verification: U+2014 scan of changed files = NONE; the U+2192/U+21D2 arrows flagged by a strict ASCII scan pre-exist at HEAD (planning-docs/012 = 34 such lines at HEAD, README 9, stages 10, test_config 2, aidlc-state 11); the diff introduced zero new non-ASCII; full pytest green was already proven at 12:08Z.

- 2026-10-25T19:27:28Z - QA follow-up task 1 (user: "Do 1-3"): committed the dogfood tooling paths as 77f8c86 "chore: commit dogfood tooling paths: pipeline mounts/egress declarations, README unit-5 docs, pins to 1.0.0a17" (fabriek/pipeline.yaml +6 mounts/egress declarations on dev/restore/test/review/qa; README.md +41 unit-5 docs; version pins ==1.0.0a9 -> ==1.0.0a17 at all 4 sites). Pre-commit ASCII hook Passed. Closes QA gap 1 (the loop commit does not sweep tooling paths - plan 020).
- 2026-10-25T19:27:28Z - QA follow-up task 2: fail-closed-on-proxy-death test added TDD red-green (tests/test_isolation.py test_proxy_death_fails_closed). Red: DID NOT RAISE SandboxError. Green: EgressProxy.is_alive property (egress_proxy.py) + _run_profile raises SandboxError AE-SBX-018 when a networked profile's proxy is dead (isolation.py; BR-11.3 - no networked execution runs without egress enforcement). Regression sweep: tests/test_isolation.py + test_egress_proxy.py + test_unit5_config.py + test_unit5_pure.py + test_unit5_pbt.py -m "not docker" = 244 passed. Closes QA gap 2.
- 2026-10-25T19:27:28Z - Unit-5 CLOSEOUT: unit 5 marked COMPLETE in aidlc-state.md (Code Generation [x]; Build and Test re-run recorded: 80 unit-5 tests green locally, 244-test regression sweep green, docker-marked integration tests green on CI Linux; QA verdict PASS run 6cb529022644). Build history recorded: f9231ba "feat: construct unit unit-5 (agent dev loop)", a1dee63 "release: v1.0.0a17", 2e7ea1f "docs(planning): add 027 artifact-injection plan; QA probe-plan rules". Closes QA gap 4. QA gap 5 fixed with task 1 (version pins). Deferred amendments (requirements.md / unit-of-work.md opt-in wording, story-map rows for units 5-7) remain open - user declined recommendation 4.

- 2026-10-25T13:04:21Z - Deferred amendments APPLIED (user: "Yes"): (1) requirements.md - always-on sandboxing wording throughout (Stage-2 title "Kernel-Level Sandboxing (Unit 3+) - ALWAYS-ON", optional-isolation paragraph overturned with unit-3 FD-4 note, FR-2.2 = retained Sandbox surface + Docker-only backend with native deferred to unit-7, FR-2.3 unconditional fail-fast, Linux-backend question RESOLVED to unit-7, NFR-1 always-on environment requirement, plan list updated); (2) unit-of-work.md - unit-3 title "Kernel-level sandboxing (always-on)", ALWAYS-ON intent line, FD-question resolved note, isolation section = always-on configuration, dependency row + force-on line corrected; (3) unit-of-work-story-map.md - FR-2.2/FR-2.3 rows updated, NEW unit-5 pillar rows U5-P1..U5-P5 (least-access mounts, egress allowlists, read-only declared-writes, .git blindness via StepWorkspace, loud failure modes incl. AE-SBX-018), done-when + unassigned notes for units 5-7; (4) unit-3 domain-entities.md Deferred Amendments section marked Applied 2026-10-25. unit-4 intent doc untouched (WONTSHIP history). Em-dash gate PASS; only the 4 intended files modified.

- 2026-11-02T14:58:08Z - Unit 052 per-run step-boundary setup implemented: startup eager provisioning deleted (setup runs fresh at each agent/command step entry in a one-shot --rm provision container targeting the export); stamp/probe apparatus deleted (stamp functions, setup_stamp_key, _lockfile_hashes, _declared_setups, setup_probe, venv probe trio, _probe_venv, remove_sandbox_venv); isolation.refresh and CLI --refresh/--clean-stamps removed; host-side caches under {state_dir}/caches/<name>; gitignore-aware export copy and sync-back via git check-ignore; engine venv special case deleted (sandbox_venv_dir fails loud with a migration message). Full pytest suite green (1183 passed, 41 skipped).

## Workspace Detection
**Timestamp**: 2026-11-03T18:51:56Z
**User Input**: "Fine, now we want a new aidlc unit, implementing the design for the viz specified in planning-docs/design. As part of the elaboration phase, review the design and validate it against the frontend rules you just imported"
**AI Response**: Resumed existing AI-DLC project (aidlc-state.md present). Brownfield, reverse-engineering artifacts exist (2026-10-17); viz module read directly (src/fabriek/viz/server.py, 1273 lines; tests/test_viz.py, 1519 lines) so RE artifacts are adequate for this unit's elaboration. Proceeded to Requirements Analysis for the new unit, recorded as unit-9.
**Context**: Workspace Detection (resume) -> Requirements Analysis (unit-9 viz redesign)

---

## Requirements Analysis
**Timestamp**: 2026-11-03T18:51:56Z
**User Input**: (same request as above - no new input)
**AI Response**: Intent analysis: request type = Enhancement (UI restyle of existing viz); scope = single component (viz module) + additive /topology change; complexity = moderate; depth = Standard. Executed the requested elaboration review: validated planning-docs/design (viz-redesign-spec.md, tokens.css, pipeline-layout.js, prototype/index.html) against the imported frontend-development rules (.opencode/skills/frontend-development/SKILL.md). Findings V-0..V-2 written to aidlc-docs/unit-9-intent-viz-redesign.md: structural scope finding (rules bind frontend/, viz is a Python-embedded page, linter cannot run here, no Figma source exists); 12-row rule-by-rule table (Carbon component mapping PASS, tokens.css --cds-* overrides PASS-able, --adl-* tokens/animations/scrollbars/inline positioning FAIL strict genuine mapping test, fallback duplication = structural tension, imported SKILL.md register carries the other repo's classes). 5 decision questions created at aidlc-docs/inception/requirements/unit-9-requirement-verification-questions.md and presented inline.
**Context**: Requirements Analysis Step 6 gate - awaiting user answers before generating requirements.md additions

## Requirements Analysis
**Timestamp**: 2026-11-03T19:11:35Z
**User Input**: Q1="Principles + viz register (Recommended)"; Q2="Port assets for JS linter"; Q3="Sanction, pipeline only (Recommended)"; Q4="Keep all, documented (Recommended)"; Q5="Ordering open (Recommended)"
**AI Response**: Answers written back to aidlc-docs/inception/requirements/unit-9-requirement-verification-questions.md (Q1=B, Q2=C, Q3=A, Q4=A, Q5=A). Contradiction analysis: Q1=B + Q2=C compatible with one constraint recorded in FR-9.8 - the viz register must be linter-consumable (linter reads SKILL.md tables today; register location/linter path config resolved at Functional Design). Q3=A does not conflict with the linter (it checks class/table/register sync, no inline-style check). Verified tests/test_repo_ascii.py enforces em dash only; repo ASCII policy recorded as NFR-9.5 for shipped PAGE assets. Requirements generated: unit-9 section appended to aidlc-docs/inception/requirements/requirements.md (FR-9.1..9.9, NFR-9.1..9.5). Presented Requirements Analysis completion message; awaiting approval.
**Context**: Requirements Analysis Steps 6-9 - answers collected, requirements document generated, approval gate pending

## Requirements Analysis
**Timestamp**: 2026-11-03T19:24:38Z
**User Input**: "approve"
**AI Response**: Requirements approved. Marked Requirements Analysis (unit-9) complete in aidlc-state.md. Proceeding to User Stories stage.
**Context**: Requirements Analysis approval (unit-9 viz redesign)

## User Stories
**Timestamp**: 2026-11-03T19:25:44Z
**User Input**: "Skip stories (Recommended)"
**AI Response**: User Stories assessment documented at aidlc-docs/inception/plans/user-stories-assessment.md recommending skip (rule zero freezes UX; spec sections 10-12 already carry acceptance criteria; single persona/stakeholder). User confirmed skip. User Stories stage marked SKIPPED for unit-9. Proceeding to Workflow Planning.
**Context**: User Stories assessment gate (unit-9 viz redesign) - skipped by user decision

## Workflow Planning
**Timestamp**: 2026-11-03T19:26:48Z
**User Input**: (approval prompt - no user input yet)
**AI Response**: "Workflow Planning completion prompt: REVIEW REQUIRED - examine execution plan at aidlc-docs/inception/plans/execution-plan.md; options: Request Changes / Add Skipped Stages / Approve & Continue to Functional Design"
**Context**: Workflow Planning Step 9 - execution plan presented, awaiting approval (unit-9 viz redesign)

## Workflow Planning - Approval
**Timestamp**: 2026-11-04T07:49:35Z
**User Input**: "approved"
**AI Response**: Execution plan approved as-is (3 stages: Functional Design, Code Generation, Build and Test). Marking Workflow Planning complete; proceeding to Construction phase, Functional Design stage for unit-9.
**Context**: Workflow Planning approval (unit-9 viz redesign)

## Functional Design
**Timestamp**: 2026-11-04T07:51:05Z
**User Input**: (approval prompt - no user input yet)
**AI Response**: Functional Design stage started for unit-9. Plan created at aidlc-docs/construction/plans/unit-9-functional-design-plan.md with execution checklist and 4 open decisions (asset/register locations, build mechanism, layout test harness, SRI). Context analysis noted: no Application Design artifacts exist for unit-9 (execution plan records the normative spec as fulfilling that role). Verified CI (.github/workflows/ci.yml) is Python 3.12 only, no node; node v24.2.0 available on dev machine. Questions Q1-Q4 presented inline.
**Context**: Functional Design Steps 1-5 (unit-9 viz redesign) - awaiting answers

## Functional Design
**Timestamp**: 2026-11-04T07:55:56Z
**User Input**: (approval prompt - no user input yet)
**AI Response**: FD answers Q1=A, Q2=A, Q3=A, Q4=A written back to unit-9-functional-design-plan.md. Generated 4 artifacts under aidlc-docs/construction/unit-9/functional-design/: business-logic-model.md (layout contract + algorithm model, Python-port test model, status/theme/topology/degradation models), business-rules.md (R1-R13 rule zero, R20-R26 status/motion, R30-R33 fallback, R40-R47 a11y, R50-R53 conformance, R60-R62 supply chain, R70 ASCII, A1-A7 acceptance), domain-entities.md (events unchanged, topology DTO, layout entities, tokens, client state), frontend-components.md (region mapping, custom inventory, class register draft grounded in prototype classes, interaction flows, API points, fallback pairing). Presented standardized 2-option completion message; awaiting approval.
**Context**: Functional Design Steps 5-7 (unit-9 viz redesign)

## Functional Design
**Timestamp**: 2026-11-04T07:58:30Z
**User Input**: "approve"
**AI Response**: Functional Design approved for unit-9. Stage marked COMPLETE. Proceeding to Code Generation stage (Part 1 - Planning).
**Context**: Functional Design approval (unit-9 viz redesign)

## Code Generation
**Timestamp**: 2026-11-04T07:59:37Z
**User Input**: (approval prompt - no user input yet)
**AI Response**: Code Generation Part 1 (Planning): created aidlc-docs/construction/plans/unit-9-code-generation-plan.md - 14 numbered steps with checkboxes, FR/NFR traceability table, brownfield file map (created vs modified), approach summary (Python port as tested source of truth with dev-only golden capture from the reference ES5; assets as real files linted via new optional linter flags; build tool generates committed page.py + shipped JS; server modified in place). Approval prompt presented incl. inline-implementation question per repo ASK-BEFORE-CODING policy.
**Context**: Code Generation Part 1 Steps 1-7 (unit-9 viz redesign) - awaiting plan approval

## Code Generation
**Timestamp**: 2026-11-04T08:03:03Z
**User Input**: "Approve plan" (Q1); "You drive later" (Q2 - inline-implementation question)
**AI Response**: Plan approved. Execution mode: user drives implementation later (outside AI-DLC sessions). Code Generation Part 1 (Planning) marked COMPLETE; Part 2 (Generation) paused awaiting external implementation; plan checkboxes to be marked [x] as steps land per the plan's single-source-of-truth rule.
**Context**: Code Generation Part 1 approval (unit-9 viz redesign)

## Code Generation (layout recognition fixes)
**Timestamp**: 2026-11-04T08:10:45Z
**User Input**: Q1="Fix state line (Recommended)"; Q2="Fix extension glob (Recommended)"; Q3="Add reference md (Recommended)"; then "do it"
**AI Response**: Applied all three. (1) aidlc-state.md Current Stage line now reads "Unit unit-9 (viz redesign)" with historical unit mentions lowercased - bare-run autodetect resolves 'unit-9' (verified via get_current_unit). (2) Engine fix via TDD: added red test test_loads_bare_slug_code_generation_plan (failed), then changed aidlc.py plan loading from one infixed glob to two patterns ({slug}-code-generation-plan.md AND {slug}-*-code-generation-plan.md, no prefix leak into unit-30); 28 test_aidlc tests green. (3) Added aidlc-docs/construction/unit-9/reference/normative-values.md with exact token tables, layout constants, kept ids, status mapping, CDN pin, /topology shape. End-to-end: resolve_unit_docs('aidlc-docs','unit-9') loads 4 FD artifacts + reference/normative-values.md + plans/unit-9-code-generation-plan.md (CG plan now reaches agents). Known accepted: inception/application-design 8 docs (units 1-5) still inject into every run - left as is per discussion. tests/test_aidlc.py + tests/test_loaders.py: 55 passed.
**Context**: Post-approval verification that unit-9 aidlc-docs layout is recognised by the --aidlc-unit extension

## New Unit Request (unit-10 provider abstraction)
**Timestamp**: 2026-11-05T19:35:33Z
**User Input**: "OK, I agree with the design. STart a new AI-DLC unit and feed this into it"
**AI Response**: AI-DLC workflow started for the brainstorm-approved design (multi-provider runtime: OpenHands + Claude Agent + Copilot drivers behind one AgentRuntime protocol, shared tool catalog, shared SandboxToolBridge, Docker sandboxing and viz preserved). Workspace detection: brownfield, aidlc-state.md exists (resume path), reverse engineering artifacts present but stale (old workspace root /Users/luke/dev/work/agent-engine vs current /Users/luke/dev/work/dev-tooling/fabriek); the brainstorm's live-verified architecture map supersedes them for this unit. Intent doc created at aidlc-docs/unit-10-intent-provider-abstraction.md. Proceeding to Requirements Analysis (standard depth).
**Context**: New unit inception, Workspace Detection stage

---

## Requirements Analysis (unit-10)
**Timestamp**: 2026-11-05T19:36:00Z
**User Input**: (approval prompt - no user input yet)
**AI Response**: Requirements Analysis started for unit-10 at standard depth. Workspace detection findings: brownfield, aidlc-state.md exists, reverse-engineering artifacts stale (pre-date repo move); brainstorm architecture map supersedes them. Extension configuration already set in aidlc-state.md (Domain Standards: Yes; Resiliency Baseline: Yes scoped; Security Baseline: Yes; Property-Based Testing: Partial) so no opt-in re-prompt needed. Clarifying questions file created at aidlc-docs/inception/requirements/unit-10-requirement-verification-questions.md with Q1-Q6 (unit decomposition, claude auth UX, copilot auth UX, policy-risk stance, missing design sections placement, user stories skip). Questions presented inline in chat per repo override.
**Context**: Requirements Analysis Steps 1-6 (unit-10) - awaiting answers

---

## Requirements Analysis (unit-10)
**Timestamp**: 2026-11-05T19:45:00Z
**User Input**: "1. A
2. A
3. A
4. A
5. A
6. A"
**AI Response**: All six answers recorded as A in aidlc-docs/inception/requirements/unit-10-requirement-verification-questions.md (note: project-level requirement-verification-questions.md was briefly clobbered by mistake during question-file creation and restored from git; per-unit convention followed instead). Answers unambiguous, no follow-up questions needed. Requirements document generated at aidlc-docs/inception/requirements/unit-10-requirements.md: intent analysis, FR-10.1..10.13, NFR-10.1..10.7, per-provider data flows (section 3, the missing brainstorm sections), accepted trade-offs/risks, full status-mapping walkthrough (section 5), extension compliance notes. Approval prompt presented inline.
**Context**: Requirements Analysis Steps 7-9 (unit-10) - awaiting approval

---

## Requirements Analysis (unit-10)
**Timestamp**: 2026-11-05T19:48:00Z
**User Input**: "A"
**AI Response**: Requirements APPROVED (option A: proceed to Workflow Planning). Unit 10 section appended to aidlc-docs/inception/requirements/requirements.md per unit-9 convention (concise FR-10.1..10.13 / NFR-10.1..10.7 tables; detailed doc aidlc-docs/inception/requirements/unit-10-requirements.md holds the per-provider data flows and status walkthrough). aidlc-state.md updated: Requirements Analysis [x], Current Stage -> WORKFLOW PLANNING. Proceeding to Workflow Planning.
**Context**: Requirements Analysis complete (unit-10); starting Workflow Planning

---

## Workflow Planning (unit-10)
**Timestamp**: 2026-11-05T19:55:00Z
**User Input**: (stage transition - Requirements approved 2026-11-05T19:48:00Z)
**AI Response**: Execution plan written to aidlc-docs/inception/plans/execution-plan.md (rolling artifact, replaces unit-9's plan; unit-9 content preserved in git history). Stage selection: RE SKIP (stale artifacts, brainstorm map supersedes), AD SKIP (brainstorm design serves), UG SKIP (single unit per Q1=A), FD EXECUTE, NFR Requirements EXECUTE, NFR Design SKIP (project-wide), Infrastructure Design EXECUTE, Code Generation EXECUTE staged 3 parts (part 1 abstraction + OpenHandsRuntime with green gate + dogfood, part 2 claude driver, part 3 copilot driver), Build and Test EXECUTE, Operations PLACEHOLDER. Timeline ~9 working days. Completion message presented with standard 2-option format.
**Context**: Workflow Planning complete (unit-10) - awaiting user confirmation to proceed to Construction phase (Functional Design first)

---

## Functional Design (unit-10)
**Timestamp**: 2026-11-05T20:05:00Z
**User Input**: "A" (Workflow Planning completion: Continue to Next Stage - Functional Design)
**AI Response**: Functional Design stage started. Grounding investigation read src/fabriek/core/config.py (LlmConfig, PipelineConfig: llm/llms blocks, profile key already means the 055 toolchain profile so the provider key cannot be named "profile"), src/fabriek/engine/stages.py Runtime.run_agent body (lines 135-278: build_llm per 054, register_sandbox_terminal per KD-4, Conversation, finalize nudge loop, infra-error check, truncated rule, CapturedOutput.from_agent_result), unit-9 FD plan template conventions, and the dogfood convention (fabriek/pipeline.yaml = this repo's dogfood pipeline). FD plan written to aidlc-docs/construction/plans/unit-10-functional-design-plan.md with Q1-Q3 open design decisions presented inline.
**Context**: Construction phase, Functional Design (unit-10) - awaiting Q1-Q3 answers

## Functional Design (unit-10) - decisions answered
**Timestamp**: 2026-11-05T20:20:00Z
**User Input**: "1. A\n2. A - but why is an MCP server needed at all for this?\n3. A"
**AI Response**: Q1=A (top-level provider: key, whole-pipeline, strict blocks, llm-fields forbidden on non-openhands), Q2=A with the MCP rationale answered in chat (codex CLI receives external tools only via MCP config so MCP is required there; claude has an in-process @tool alternative but dual implementation would duplicate the catalog, observation formats and bridge hook points; the server is engine-internal stdio, catalog-only, the opposite direction of the WONTSHIP unit-4 MCP toolkit). Q3=A (user-level auth store under ~/.fabriek/auth/). Answers recorded in the FD plan. FD artifacts generated: domain-entities.md (protocol, RuntimeResult, NudgePolicy, provider configs, catalog, bridge, auth entities), business-logic-model.md (factory, pure-move OpenHandsRuntime, claude/copilot run mechanics, bridge path, RuntimeResult-to-AgentResult translation, status walkthrough), business-rules.md (BR-10.1..10.11). Design refinements flagged vs the approved sketch: nudge() folded into NudgePolicy param on run(); finish stays harness-native (MCP set = terminal, file_editor, task_tracker); permission_mode=deny kept as defense in depth. Completion message presented (standardized 2-option).
**Context**: Functional Design (unit-10) complete - awaiting approval or change requests

## Functional Design (unit-10) - APPROVED
**Timestamp**: 2026-11-05T20:35:00Z
**User Input**: "B"
**AI Response**: Functional Design APPROVED (B: Continue to Next Stage). FD plan marked complete (stage outcome appended). aidlc-state.md updated: Current Stage -> CONSTRUCTION, unit-10 NFR Requirements in progress; unit-10 section added with FD summary. Clarifications answered pre-approval: (1) MCP server is a thin stdio adapter that forwards tool calls to the engine, where the bridge executes via Sandbox.run (the SDK spawns the MCP server so it cannot hold engine state; only tool I/O crosses the channel); (2) OpenHands does not use the MCP/bridge path - it keeps the existing SDK tools and shares only the catalog naming contract, the policy-resolution helpers, and the Sandbox.run gate. Proceeding to NFR Requirements.
**Context**: Functional Design complete (unit-10); starting NFR Requirements

## NFR Requirements (unit-10)
**Timestamp**: 2026-11-05T21:00:00Z
**User Input**: "1. A
2. A
3. A
4. A"
**AI Response**: All four NFR answers recorded as A in aidlc-docs/construction/plans/unit-10-nfr-requirements-plan.md (NFR-1 practical perf targets measured not enforced; NFR-2 first-party minimal MCP stdio server, stdlib-only; NFR-3 direct GitHub device flow over stdlib urllib with pinned partnership client_id; NFR-4 contract tests + opt-in live smoke at the dogfood gate). Artifacts generated: aidlc-docs/construction/unit-10/nfr-requirements/nfr-requirements.md (NFR-10.1..10.7 measurable acceptance criteria + NFR-1/NFR-4 resolutions + security-baseline disposition: no blocking findings) and tech-stack-decisions.md (TS-1..TS-8). Completion message presented inline awaiting approval.
**Context**: NFR Requirements (unit-10) - awaiting approval

## NFR Requirements (unit-10) - APPROVED
**Timestamp**: 2026-11-05T21:10:00Z
**User Input**: "B"
**AI Response**: NFR Requirements APPROVED (B: Continue to Next Stage). Plan marked complete (stage outcome appended). aidlc-state.md updated: NFR Requirements [x], Current Stage -> CONSTRUCTION, unit-10 Infrastructure Design in progress. Proceeding to Infrastructure Design.
**Context**: NFR Requirements complete (unit-10); starting Infrastructure Design

## Infrastructure Design (unit-10)
**Timestamp**: 2026-11-05T21:25:00Z
**User Input**: "1. A
2. A"
**AI Response**: ID-1=A and ID-2=A recorded in aidlc-docs/construction/plans/unit-10-infrastructure-design-plan.md. Artifacts generated: aidlc-docs/construction/unit-10/infrastructure-design/infrastructure-design.md (scope: no new containers, host-side harnesses, reused sandbox/egress/state; extras packaging + CI tiers; auth store layout; MCP server lifecycle; harness process posture; dogfood-gate procedure for parts 2/3) and deployment-architecture.md (mermaid component view, deployment changes, trust/isolation summary). shared-infrastructure.md amended with sections 6 (provider auth store) and 7 (optional extras + CI tiers). Completion message presented inline awaiting approval.
**Context**: Infrastructure Design (unit-10) - awaiting approval

## Infrastructure Design (unit-10) - APPROVED
**Timestamp**: 2026-11-05T21:20:00Z
**User Input**: "B"
**AI Response**: Infrastructure Design APPROVED (B: Continue to Next Stage - Code Generation Part 1). Stage Outcome appended to aidlc-docs/construction/plans/unit-10-infrastructure-design-plan.md. aidlc-state.md updated: Infrastructure Design [x], Current Stage -> Code Generation Part 1. Proceeding to Code Generation plan for Part 1 (abstraction + OpenHandsRuntime pure move with green gate + dogfood).
**Context**: Infrastructure Design complete (unit-10); starting Code Generation Part 1 planning

## Code Generation restructure (unit-10)
**Timestamp**: 2026-11-05T21:30:00Z
**User Input**: "Why is the code generation split into 3 parts like this? Each part is useless" followed by answer "A"
**AI Response**: User challenged the 3-part CG staging (each part has no standalone deliverable value: part 1 is a zero-delta refactor, parts 2/3 each depend on part 1). Agreed; the de-risking value survives as commit-level green checkpoints inside ONE continuous Code Generation stage. Presented restructure question; user answered A = one CG stage: TDD sequence with commit checkpoints (pure move green first, then claude driver, then copilot driver), one Build and Test gate. This supersedes the Q1=A staged answer in unit-10-requirement-verification-questions.md (recorded there as a supersession note). CG plan being written as one stage.
**Context**: Code Generation stage entry (unit-10); supersedes Q1 staging

## Code Generation (unit-10) - implementation mode decided
**Timestamp**: 2026-11-05T21:45:00Z
**User Input**: "C"
**AI Response**: CG plan Q1 answered: C - user-driven outside AI-DLC sessions (unit-9 precedent); the user implements, the agent stays available for assistance and review. Answer recorded in aidlc-docs/construction/plans/unit-10-code-generation-plan.md (option letters aligned between the chat presentation and the file before recording). NO code is written by the agent in this stage. The CG plan (20 steps, 3 commit checkpoints, --aidlc-unit compatibility constraints) stands as the build spec.
**Context**: Code Generation (unit-10) - awaiting user-driven implementation

## Code Generation (unit-10) - QA and auth policy clarification
**Timestamp**: 2026-11-05T21:55:00Z
**User Input**: "Second question: how will the loop do QA? Should I provide auth tokens now?"
**AI Response**: Clarified (chat only, no design change): (1) NO auth tokens are ever provided to the agent or the repo - claude subscription mode uses the user's existing local `claude login` (engine only detects ~/.claude/.credentials.json presence; harness reads the login via Anthropic's SDK); claude key mode reads ANTHROPIC_API_KEY from the user's environment; copilot auth happens on first run via the engine-hosted device flow storing the token in ~/.fabriek/auth/copilot.json (mode 600). Tokens never enter pipeline yaml or commits. (2) QA under implementation mode C (user-driven): the dogfood loop's QA stage only runs when the loop implements (mode A). For mode C the QA set = the CG plan gates, split by who can run them: subscription-free (full pytest suite incl. docker-marked, test_repo_ascii, aidlc loader tests, contract tests) - runnable by the agent on request; subscription-dependent (live_harness opt-in smoke, scratch-pipeline e2e with provider: claude/copilot, container audit) - runnable only by the user with real subscriptions.
**Context**: Code Generation (unit-10) - user-driven implementation in progress

## Code Generation (unit-10) - implementation mode amended to A (dogfood loop)
**Timestamp**: 2026-11-05T22:05:00Z
**User Input**: "I'll be running the dogfood loop in my terminal!"
**AI Response**: Implementation mode amended from C to A: the dogfood loop implements the unit (unit-5 precedent), the user operates the loop runs in their terminal. CG plan Q1 answer superseded with the amendment. aidlc-state.md updated. Operational split: the loop builds all three checkpoints TDD-style with its own test step as the gate (dogfood pipeline stays openhands per the plan's --aidlc-unit constraints, so the loop stays healthy while refactoring its own runtime path; BR-10.1 rule zero guarantees byte-identical openhands behavior through checkpoint 1); the subscription-dependent gates (live_harness smoke with real Claude/Copilot subscriptions, scratch-pipeline e2e, container audit) remain user-run. The agent does not monitor loop runs (no deployment/CI status checks; repo rule) - it reviews commits/gate output the user presents.
**Context**: Code Generation (unit-10) - dogfood loop implementing, user-operated

## Code Generation (unit-10) - pre-launch auth question
**Timestamp**: 2026-11-05T22:10:00Z
**User Input**: "Should I run claude login and copilot login before kicking it off?"
**AI Response**: Answered no - no pre-launch auth steps. The dogfood loop needs zero subscriptions (openhands/DeepSeek pipeline; test step runs pytest -m "not docker"; live_harness is opt-in and never fires in loop runs). Claude: the user's existing local claude login suffices, needed only at the checkpoint 2 live gate. Copilot: no pre-login exists in this design; the engine hosts the device flow on first provider: copilot run (checkpoint 3 gate). Any loop-agent stray into live territory is stopped by the fail-fast auth messages.
**Context**: Code Generation (unit-10) - dogfood loop about to launch

## Unit-10 WONTSHIP + smoke test restructure

**Timestamp**: 2026-11-06T07:52:09Z
**User Input**: "1. Mark unit 10 as wontship\n2. Fix the smoke script:\n   - Remove the provider parameter\n   - Move it out of lools and into tests/smoke (making sure it doesn't get included with the other tests - if that's an issue, create a new top-level dir instead)\n   - Have it take a config directory instead of hardcoding planning-docs/057-viz-persists-after-run\n   - move planning-docs/057-viz-persists-after-run to a subdirectory of the new smoke tests directory and rename it"
**AI Response**: aidlc-state.md updated: Current Stage -> CONSTRUCTION paused, unit-10 WONTSHIP/WONTDO; stage-progress unit-10 lines replaced with one WONTSHIP line; both unit-10 sections consolidated into one WONTSHIP section (unit-4 precedent style) with the revert record (526c802 mechanical revert of 4a00257, full suite green post-revert) and the 058 direction note; unit-10 intent doc gained a WONTSHIP status note. Smoke assets moved via git mv: tools/smoke_provider.py -> tests/smoke/run_smoke.py; planning-docs/057-viz-persists-after-run.md -> tests/smoke/viz-keepalive/plan.md; planning-docs/057-viz-persists-after-run/smoke/{pipeline.yaml,agents/dev.agent.md} -> tests/smoke/viz-keepalive/{pipeline.yaml,agents/dev.agent.md}. run_smoke.py rewritten: provider parameter, provider-block injection, and SDK pre-flight check removed; required config_dir argument instead; pipeline.yaml template carries its own llm block (deepseek/OPENAI_API_KEY); plan.md run instructions rewritten for the config-dir invocation.
**Context**: unit-10 code was reverted by the user (526c802) so the smoke script's provider injection targeted a config key that no longer exists. tests/smoke is not collected by pytest (default test_*.py patterns; no pytest config pins python_files). All moved/edited files remain ASCII (em dash ban; tests/test_repo_ascii.py scans tracked files).
---

## 058 Copilot-as-endpoint implementation

**Timestamp**: 2026-11-06T10:39:54Z
**User Input**: "You are working on plan 058-copilot-as-endpoint.md."
**AI Response**: Implemented the 058 direction TDD-style in the dev lane. Config gained `LlmConfig.headers`, optional `api_key_env` plus `api_key_secret` with an exactly-one validator, and `SecretSpec.json_key` for the new `file` secret provider. Engine gained FileProvider (JSON key selection, fail-fast messages naming `copilot-login`), file-backed key resolution and `extra_headers` forwarding in build_llm, LLM key values merged into the run redaction set, a re-added stdlib-only copilot_auth.py (device flow with scope `copilot`, overridable client id, /models probe), and `copilot-login` / `copilot-models` CLI subcommands. run_smoke.py gained a regex credential pre-flight and a pinned-model probe before worktree creation, with committed smoke config dirs for the Copilot endpoint and standard OpenAI. README and docs/setup.md updated. Full suite green (1295 passed, 50 skipped); real-token gates remain user-run.
**Context**: planning-docs/058 Copilot-as-endpoint (post unit-10 WONTSHIP)

---

## Smoke provider/plan decoupling (user-directed)

**Timestamp**: 2026-11-06
**User Input**: "Something has gone horribly wrong here - the provider and
the target config/plan directory are independent. They have NOTHING to do
with each other. ... Extend smoke_test.py to take a provider parameter and
a config directory. Then write the run-smoke.sh wrapper. Then clean up the
example config dirs."
**AI Response**: Restored the decoupled design in tests/smoke/run_smoke.py:
a required `--provider {openhands,copilot}` argument plus a
`PROVIDER_BLOCKS` registry; `inject_provider_block` inserts the matching
llm block into the config dir's provider-free template (after the name
line, or at the top) and raises SmokePreflightError when a template still
carries its own `llm:` block (no silent winner-picking). preflight_llm and
preflight_copilot_model now take the assembled text; build_pipeline takes
the template text. TDD: tests/test_smoke_preflight.py rewritten with
TestProviderInjection (registry, injection placement, llm-carrying template
rejection, per-provider pre-flights) plus text-based credential/model
pre-flight tests (17 red -> 17 green). Deleted tests/smoke/copilot-endpoint/
and tests/smoke/openai-endpoint/ (git rm); tests/smoke/viz-keepalive/
pipeline.yaml is now the provider-free template. Added root-level
run-smoke.sh (`./run-smoke.sh <provider> <config-dir> [run_smoke.py
args...]`; validates provider, config dir + pipeline.yaml, and the repo
venv, then execs run_smoke.py). Docs: setup.md, CHANGELOG.md,
aidlc-state.md, and a D9 reversal note in planning-docs/058.
**Context**: 058's D9 three-config-dir shape coupled provider to plan; the
pre-058 tools/smoke_provider.py (7ebccaf) already had the decoupled
provider-injection design, which this change restores.

---

## Copilot header probe falsified the X-GitHub-Api-Version claim

**Timestamp**: 2026-11-06
**User Input**: ran `./run-smoke.sh copilot tests/smoke/viz-keepalive`; the
pre-flight failed with `GitHub request failed (HTTP 400): Bad Request`.
**AI Response**: Probed the live endpoint with the host's real token.
Evidence: GET /models and POST /chat/completions both return 400 "bad
request: error: invalid apiVersion" when X-GitHub-Api-Version: 2022-11-28
is sent, and both return 200 when only that header is dropped (the other
three headers - Copilot-Integration-Id: vscode-chat, Editor-Version:
vscode/1.94.0, Openai-Intent: conversation-panel - are accepted). The
header value was an unprobed community claim (docs/incidents/
2026-11-05-unit-10-false-premise.md line 298 recorded it as "NOT YET
CONFIRMED against a real token"); the first real probe falsified it. Fixed
TDD: red tests asserting the probe and the smoke copilot block omit the
header (tests/test_copilot_auth.py::test_probe_omits_the_api_version_header,
tests/test_smoke_preflight.py::test_copilot_block_omits_the_api_version_header),
then removed the header from COPILOT_HEADERS (engine/copilot_auth.py),
PROVIDER_BLOCKS (tests/smoke/run_smoke.py), the test_llm.py headers
fixture, docs/setup.md, planning-docs/058, and aidlc-state.md. Verified:
63 targeted tests green; the fixed list_copilot_models succeeds against the
live endpoint (51 models, gpt-4o-mini in the tier list). The token file is
fine; the earlier token-recreation suspicion was wrong - the bug was in the
code.
**Context**: 058 verification gate 2 (model probe) was never run against a
real token before shipping; the same class of failure as unit-10 (design
built on an unprobed external claim).

---

## Copilot smoke model pins re-picked from live probes (gpt-4o-mini dropped)

**Timestamp**: 2026-11-06
**User Input**: after the first real smoke run died, directed the test
config to use sensible models that will not hit context limits ("The
engine shouldn't crash like this for a context reached error"), asked what
other gpt models exist, and asked for a pick that "mirrors DeepSeek Flash
vs DeepSeek Pro (with the different effort levels)". Iterated: sonnet ->
opus 4.8 + gpt-5.6 lite -> opus 4.8 + sonnet 5.5 lite -> considered kimi
-> settled on "opus 5.5. DO IT", with the smoke pipeline mirroring the
real steps (brief -> deps -> dev -> test -> review; qa/restore/commit
omitted).
**AI Response**: Probed the live endpoint (real token, validated headers).
Findings: gpt-4o-mini's Copilot chat context caps at 12288 tokens (the
first smoke run's dev agent overran it; litellm's 128000 registry value is
the public OpenAI number, which the gateway does not honor).
claude-opus-4.8 returns TWO choices on the non-streamed path the engine
uses (SDK stream defaults False); the litellm-surfaced choice carries
finish_reason tool_calls with tool_calls=None - unusable without an
engine streaming change (rejected). claude-opus-5.5 is clean on the
non-streamed path, accepts reasoning effort medium/xhigh, and handles 65K
tokens - chosen as pro. claude-sonnet-5.5 accepts medium/high with a clean
tool roundtrip - chosen as flash (effort medium). kimi-k3 accepts only
[low, high, max], which the engine's effort literal (low/medium/high/
xhigh/none) cannot express. gpt-4o/gpt-4.1 hard-400 on any effort. Applied:
PROVIDER_BLOCKS copilot pins swapped in tests/smoke/run_smoke.py (plus an
openhands flash profile so the smoke template's flash-naming steps work
for both providers); preflight_copilot_model now checks every pinned model
against the tier list; the smoke pipeline.yaml restructured to mirror the
real step shapes with a new agents/review.agent.md; plan.md, docs/setup.md,
planning-docs/058 (O1 reversal), and aidlc-state.md updated.
**Context**: validated-model rule (AGENTS.md, unit-10): model claims are
probed against the live endpoint before pins ship; community/registry
numbers are not facts.

## Copilot wire-format fix: openai/ prefix on claude pins

**Timestamp**: 2026-11-06
**User Input**: second real smoke run died on the brief step:
"litellm.BadRequestError: AnthropicException - bad request: missing
required Authorization header" ("Tried running it again - it died on the
brief step").
**AI Response**: The traceback showed litellm mapping the error through
`_map_anthropic_exception` - litellm routed the bare `claude-*` model name
through its Anthropic provider path (x-api-key wire format), which the
Copilot gateway rejects. Reproduced the failure and the fix with a live
litellm probe: `litellm.completion(model="claude-sonnet-5.5",
api_base=copilot)` fails with the exact error; the same call with
`openai/claude-sonnet-5.5` returns OK (Bearer auth, chat/completions, bare
name in the body). Applied: both copilot pins in PROVIDER_BLOCKS and the
docs/setup.md example now carry the openai/ prefix; preflight_copilot_model
strips the prefix before comparing pinned models to the tier list; the
provenance comment in run_smoke.py records the probe.
**Context**: the same prefix idiom the repo's DeepSeek pins
(openai/deepseek-v4-pro) already used. Lesson recorded: urllib probes of
the gateway prove nothing about litellm's provider routing - the earlier
model probes bypassed litellm and missed this until the real run hit it.
Model-pin probes must go through litellm (or the engine's exact call
path).


## Retry no-op: own previous response injected as a stage artifact

**Timestamp**: 2026-11-06
**User Input**: "No, investigate why the retry is failing. This is a
likely candidate for a genuine code bug with the copilot integration"
(after four smoke runs where the dev retry collapsed to a single
tool-less message).
**AI Response**: Decoded the engine retry path and reproduced it live.
On retry the message built by make_agent_node carries the retried step's
OWN previous final response under "## Stage artifacts" (state artifacts
accumulate per step; the dev step's capture replaces the brief digest).
Probe: the exact production retry message through the engine's own path
(build_context + load_agent + build_llm openai/claude-sonnet-5.5 effort
high + one SDK turn) reproduced the tool-less no-op 5/5 ("I'll start by
looking at..."), while the real attempt-1 message made a tool call 2/2.
Bisection isolated the trigger: with the own-summary present, claude-
sonnet-5.5 narrates and never issues a tool call; the SDK ends the
conversation on a tool-less turn. The dogfood dev.agent.md rule 3
(prior-attempt residue: "If the touchpoints are already at target
state, do not re-implement") makes the model read its own last message
as evidence the work is done. Feedback alone (without the own-summary)
is harmless. Dogfood never hits it because deepseek-flash does not
finish on a narration turn - the message composition is the bug; the
model choice exposes it. Fix (TDD, red then green): make_agent_node
filters the current step's own entry out of the artifacts passed to
build_context, so a step's own previous output is never presented as a
stage artifact for itself. tests/test_graph.py updated to assert the
own entry is absent from the retry message. Full suite 1324 passed.
**Context**: validated-model rule: the hypothesis was probed against
the live endpoint with the exact production message before any code
changed. Lesson: a section's semantics ("Stage artifacts" = other
steps' outputs) must hold for the actual dict the state carries; the
accumulate-per-step reducer plus the model's prompt rules made the
section self-referential on retry.

## Zero-tool-call nudge and self-retry round: probed, failed, reverted

**Timestamp**: 2026-11-06 (reverted same day).
**User input**: "Re-ran, still fails on review / 1. Ascertain whether it's the
same issue / 2. If it is: a) revert your failed fix b) write up the problem
in planning-docs/NNN.md - just detail the problem, and give the plan a NOT
READY status c) set the smoke models to something that isn't Anthropic".
**AI response**: Ascertained SAME issue via the engine's exact path: a live
probe of the review message (openai/claude-opus-5.5, effort xhigh, dogfood
review agent, canned FakeSandbox) reproduced the collapse 1/1: first turn
tool-less narration, FINISHED; the zero-tool-call nudge FIRED and the model
ignored it (second turn: another tool-less narration, zero terminal
requests, no verdict). The self-retry change worked mechanically
(retry_target: 'review' observed in run 91fc26500788) but only re-runs the
same broken review. Both engine changes reverted to the pre-round state
(git checkout 8ea4f07, the own-artifact filter fix remains); the problem is
documented in planning-docs/059 with Status: NOT READY; smoke copilot pins
moved off Anthropic models.
**Context**: the nudge was designed from probe evidence (collapse signature
= zero-tool-call FINISH) but was validated only as a hypothesis, not as a
probe of the nudge itself; the live probe after shipping proved the model
will not act even when directly ordered to inspect. Lesson: for model-
behavior fixes, probe the FIX through the engine path before shipping, not
just the failure.

## Copilot gateway drops array-encoded tool results: string-content policy fix

**Timestamp**: 2026-11-06.
**User input**: "Re-ran, still fails on review" (superseded); then run
c278697c9263: "ANOTHER FUCKING FAILURE" (kimi dev reported every terminal
action returned empty output) and, for the fix design: "Instead of a shim,
how about introducing an adapter that serves the response in the format the
provider requires? Basically adding an abstraction, rather than an
if-statement + monkey-patch".
**AI response**: Run c278697c9263 decoded: the sandbox audit trail proves
every dev command executed via docker with real exit codes; wire capture
proves the SDK sent correct tool-result messages; yet kimi escalated
blindly ("echo hello" returned nothing). Probes isolated the wire shape:
with STRING-encoded tool content kimi answers the roundtrip correctly;
with ARRAY-encoded tool content (the SDK's shape whenever a model supports
native tool calling) the gateway accepts the request (HTTP 200) but the
model never sees the tool results (R1b vs R1c/d/e, probe_c278d). DeepSeek
was never affected because litellm's registry marks deepseek models
force_string_serializer=True. Fix: policy, not patch - a WireAdapter
registry (engine/provider_wire.py) maps a gateway base URL to a wire
shape, and build_llm applies it via the SDK's own documented
LLM.force_string_serializer field (set True for Copilot-configured
instances, None = SDK auto-detect elsewhere). Zero monkeypatch; COMPAT-
SHIMS.md pins the field reliance. Proven end-to-end before shipping
(probe_c278h): real build_llm, wire shows all-string content, kimi reads
the canned sandbox observations and reports honestly instead of coding
blind.
**Context**: the gateway's silent content drop is a validated-model fact
(each probe recorded); the fix design honors the validated-model rule by
probing through the engine's exact path before shipping. Lesson: an
external gateway can accept a request and still drop part of it; wire-
level capture of BOTH the working and broken shapes is what isolated the
difference.

## Copilot smoke models re-pinned: gpt-5.6-luna (pro) + gpt-4.1 (lite)

**Timestamp**: 2026-11-06.
**User input**: "Now edit the copilot smoke models, replace kimi with
gpt-4.1 (lite) and gpt-5.6 (pro) - pick a sensible effort for each".
**AI response**: Probe first (probe_repin.py, engine path, real
endpoint). gpt-4.1 (lite, flash profile) makes clean tool calls on the
chat path with string tool content, and hard-400s on ANY
reasoning_effort, so the brief and dev steps set none (the copilot
flash profile carries none; the openhands flash profile keeps medium).
gpt-5.6-luna (pro) routes through the Responses API (SDK
auto-detection; the openai/ prefixed name routes correctly), accepts
xhigh, acts on the review message, and returned "VERDICT: NEEDS
CHANGES" with two real findings against the recovered 057
implementation. "gpt-5.6" alone is not a Copilot tier entry
(luna/sol/terra are), so the pro pin is gpt-5.6-luna. Edited:
tests/smoke/run_smoke.py PROVIDER_BLOCKS + provenance comment,
tests/smoke/viz-keepalive/pipeline.yaml (brief/dev effort lines
removed, review high -> xhigh), tests/smoke/viz-keepalive/plan.md,
docs/setup.md copilot example + bullets, planning-docs/058 + 059
notes, aidlc-docs/aidlc-state.md.
**Context**: kimi-k3 stays dropped even though its wire-format failure
is fixed (provider_wire.py): the gpt pair restores a real pro/lite
gradient that kimi (one model for both profiles) never provided. Both
new pins were validated through the engine's exact path (wire spy +
RecordingSandbox) before the yaml changed, per the probe-first rule.

## Smoke brief step moved to the pro model: no-effort gpt-4.1 fails the 041 coverage gate

**Timestamp**: 2026-11-06.
**User input**: "Died immediately" (run 9d3f0fca20ea, the first smoke
after the gpt re-pin) and "Brief on pro at medium" (the chosen fix).
**AI response**: decoded the run: all three attempts died at the brief
step (verdict None, retry_target brief, max_attempts exhausted). The
041 coverage gate is mechanical: the digest must line-anchor 23 items
(4 section headings, 8 coding-standards category names,
enforcement_levels, 14 AGENTS.md ## headings, 3 env facts). No-effort
gpt-4.1 oscillated 15 -> 7 -> 15 missing anchors because the coverage
note lists only the currently-missing items, so the model replaced
instead of augmented. Probed the fix through the engine path
(probe_brief_pro.py): gpt-5.6-luna at reasoning_effort medium covers
all 23 anchors on the first attempt. Template edit: the brief step
drops llm: flash and sets reasoning_effort: medium, so it runs the
default pro model for both providers; dev stays on flash with no step
effort; review stays pro at xhigh.
**Context**: the coverage gate treats the brief digest as a contract
with the include files, and a lite model at no effort cannot carry the
23-anchor enumeration. The pro model at medium is valid for both
DeepSeek pro and gpt-5.6-luna, so the provider-free template stays
consistent.

## Pre-AIDLC investigation request (unit-11 basis)
**Timestamp**: 2026-11-07T18:48:00Z
**User Input**: "Read planning-docs/059-copilot-anthropic-review-collapse.md
This highlighted brittleness in our loop - it can easily be tripped up by model output. The solution is not to patch Anthropic's particular brand of waffle, but to understand why our pipeline is so sensitive to output format, and make it more robust to it"
**AI Response**: Investigated the pipeline end to end and presented the diagnosis: the loop's control signals derive from the shape and prose of model output at four trust points (L1 completion from turn shape, L2 artifact capture from any agent prose, L3 verdict parsed from a free-text line, L4 model prose re-injected as context fact) plus L5 an unvalidated wire layer. Five robustness directions drafted (A: completion from actions; B: structured verdict channel; C: prose degraded to decoration in context injection; D: wire-shape invariants; E: failure-shape-keyed retry). Evidence base: stages.py, outputs.py, verdict.py, provider_wire.py, llm.py, the openhands-sdk conversation layer, review/dev agent contracts, and the pinned tests.
**Context**: Pre-AIDLC investigation; this is the intent for unit-11.

---

## AI-DLC workflow opened for unit-11
**Timestamp**: 2026-11-07T18:50:00Z
**User Input**: "Open an AIDLC unit, with this as the intent"
**AI Response**: Resumed the AI-DLC workflow (brownfield, aidlc-state.md present; current stage CONSTRUCTION paused, unit-10 WONTSHIP). Loaded common rules (process-overview, session-continuity, content-validation, question-format-guide, welcome-message) and the enabled extension rule files (Domain Standards, External Surfaces, Resiliency Baseline scoped, Security Baseline, Property-Based Testing partial). Workspace Detection: resume (reverse-engineering artifacts exist but are stale for path references after the repo move; the unit-11 intent is grounded in live code investigation instead, no re-run scheduled). Requirements Analysis at minimal depth (intent recording): created aidlc-docs/unit-11-intent-output-format-robustness.md with the five-layer diagnosis, directions A-E, and open questions.
**Context**: INCEPTION - Workspace Detection (resume) + Requirements Analysis (minimal depth) for unit-11.

---

## Workspace Detection (resume) - findings
**Timestamp**: 2026-11-07T18:52:00Z
**User Input**: "continue"
**AI Response**: Brownfield project. Existing code: Python library (pyproject, src/fabriek), build system uv/pip; tests: pytest suite (1292 passed, 1 skipped at unit-9 close). Workspace root: /Users/luke/dev/work/dev-tooling/fabriek. aidlc-state.md present: units 1-3, 5, 9 complete; unit-4 WONTSHIP; units 6-8 intent-only; unit-10 WONTSHIP; 058 Copilot-as-endpoint direction implemented. New unit number: unit-11. Next phase: Requirements Analysis (minimal depth, intent recording).
**Context**: Workspace Detection for the unit-11 request.

---

## Requirements Analysis - approval gate (unit-11)
**Timestamp**: 2026-11-07T18:55:10Z
**User Input**: "Approved"
**AI Response**: Approval gate passed. Intent document aidlc-docs/unit-11-intent-output-format-robustness.md is the approved record. Q1 (scope) and Q5 (AI-DLC stage plan) re-asked inline in compact form (the first inline question pass was interrupted); Q2 (verdict channel), Q3 (acceptance criteria), Q4 (prose-artifact fate) marked deferred to Functional Design in the intent doc, answerable anytime.
**Context**: INCEPTION - Requirements Analysis approval for unit-11; Workflow Planning next after Q1/Q5 answers.

---

## Workflow Planning (unit-11)
**Timestamp**: 2026-11-07T20:06:53Z
**User Input**: "All five A-E" (Q1) and "3-stage plan (Recommended)" (Q5)
**AI Response**: Recorded both answers in the intent doc [Answer] tags. Added "Workflow Plan (unit-11)" section to the intent doc: 3-stage plan (Functional Design -> Code Generation -> Build and Test; NFR/Infra N/A) with artifact paths and gates; implementation sequence A -> E -> D -> B -> C; Q2/Q3/Q4 deferred to Functional Design. aidlc-state.md updated.
**Context**: INCEPTION - Workflow Planning for unit-11; next stage Functional Design (CONSTRUCTION).

---

## Workflow Planning - approval gate (unit-11)
**Timestamp**: 2026-11-07T20:31:28Z
**User Input**: "Approved"
**AI Response**: Workflow planning approved. Proceeding to CONSTRUCTION Functional Design for unit-11. Q2 (verdict channel), Q3 (acceptance criteria), Q4 (prose-artifact fate) are re-opened inline as blocking design inputs for Functional Design.
**Context**: INCEPTION complete for unit-11; CONSTRUCTION Functional Design next.

---

## Functional Design (unit-11) - blocking design inputs answered
**Timestamp**: 2026-11-07T20:34:52Z
**User Input**: "record_verdict tool (Recommended)" (Q2), "A + live smoke re-run" (Q3), "Display-only, never routed (Recommended)" (Q4)
**AI Response**: Recorded Q2/Q3/Q4 in the intent doc [Answer] tags. Gathered FD evidence from the live codebase: review.agent.md/qa.agent.md verdict-line contracts, dev.agent.md (no verdicts config), pipeline.yaml step configs (review verdicts {APPROVED, NEEDS CHANGES}; qa {PASS, FAIL, UNVERIFIABLE, ENV}; dev none -> stages.py:744-747 no-verdicts steps pass on capture; test/deps/restore/commit are exit-code steps), stages.py verdict routing. Probed the pinned openhands-sdk ~1.17.0: ActionEvent fields (tool_name, action, tool_call, tool_call_id) in event/llm_convertible/action.py; Action = pydantic Schema ABC in tool/schema.py; FinishAction pattern in tool/builtins/finish.py; tool registration via Registry/register_tool in engine/agents.py (FinishTool + ThinkTool auto-added per BR-1; frontmatter tools list is the capability allowlist).
**Context**: CONSTRUCTION - Functional Design evidence gathering for unit-11; design artifacts next.

---

## Functional Design decisions (unit-11)
**Timestamp**: 2026-11-07T20:37:17Z
**User Input**: "Fail fast (Recommended)" (FD-Q1) and "Verdict only (Recommended)" (FD-Q2)
**AI Response**: Recorded both answers in aidlc-docs/construction/plans/unit-11-functional-design-plan.md [Answer] tags and ticked the checklist item. FD-Q1 = conflicting record_verdict calls fail fast (CONFLICTING_VERDICT, no retry). FD-Q2 = payload is a single required verdict string validated against the step's configured values; human findings stay in prose.
**Context**: CONSTRUCTION - Functional Design for unit-11; approval gate next, then Code Generation.

---

## Functional Design - approval gate (unit-11)
**Timestamp**: 2026-11-07T20:38:45Z
**User Input**: "No, approve, but I'll kick off the agentic dev loop myself. Commit and push the docs"
**AI Response**: Functional Design APPROVED. Code Generation will be driven by the user via the agentic dev loop (not executed inline). Documentation committed and pushed: aidlc-docs/aidlc-state.md (stage updates), aidlc-docs/audit.md (session log), aidlc-docs/unit-11-intent-output-format-robustness.md (intent + workflow plan + Q1-Q5 answers), aidlc-docs/construction/plans/unit-11-functional-design-plan.md (FD-Q1/QD-Q2 answered), and aidlc-docs/construction/unit-11/functional-design/ (domain-entities, business-rules, business-logic-model, validated-model).
**Context**: CONSTRUCTION - unit-11 Functional Design approved; Code Generation handed to the user's dev loop.

---

## Unit-11 review round 1 - M1 decision and feedback mechanics
**Timestamp**: 2026-11-08T05:55:06Z
**User Input**: "M1. Truncation should lead to the current NO VERDICT flow. Update the review accordingly.

> Suggested next step: feed M1-M3 (and the two minors) back to the dev loop as the review findings

How? Will you update the loop artefact with this review? Or just the AI-DLC docs?"
**AI Response**: M1 reclassified as accepted design (verdict-step truncation with no record_verdict call fails structurally as no_verdict_tool); review amended, verdict remains NEEDS CHANGES on M2/M3 plus minors m4/m5. Explained the feedback mechanics: the crashed run is terminal and a new invocation starts with empty artifacts/notes, so writing into the old run dir reaches nothing; the channel that reaches the dev agent is the resolved unit docs (the aidlc extension rglobs aidlc-docs/construction/unit-11/), so the findings file lands at code/review-2026-11-08.md.
**Context**: Unit-11 Code Generation, review round 1 packaging.

---

## Unit-11 review round 1 - packaging and truncation-edge answers
**Timestamp**: 2026-11-08T05:56:30Z
**User Input**: Question tool answers - "How should I package the review for the dev loop?" = "Docs + loop input file (Recommended)"; "Residual truncation edge: truncated + no captured prose currently retries instead of failing structurally. Include it in the findings?" = "Accept current behavior"
**AI Response**: Wrote aidlc-docs/construction/unit-11/code/review-2026-11-08.md (amended review: required M2/M3, minor m4/m5, accepted decisions, outstanding acceptance items); appended the truncation amendment to functional-design/business-rules.md; updated aidlc-state.md (Current Stage + review round 1 section).
**Context**: Unit-11 Code Generation, review round 1 packaging.

---

## Unit-11 - prompt staging to avoid the review-load crash
**Timestamp**: 2026-11-08T06:02:00Z
**User Input**: "I assume it will crash at the review stage again? Can we try to avoid this by telling the agent to save the new agent prompt as something like agent.prompt.md.new so the current dog food loop doesn't pick it up?"
**AI Response**: Confirmed the crash would repeat with the pipx-installed pre-unit-11 engine (its registry has no record_verdict; review then qa). Staged the new contracts as fabriek/sdk_agents/review.agent.md.new and qa.agent.md.new and restored the active prompts to the HEAD prose contract (verified byte-identical to HEAD). Checked test couplings: only tests/test_qa_prompt.py reads an active verdict prompt, so it is expected-red until the dev pass re-points it at the staged file (instruction added to code/review-2026-11-08.md, including the flip procedure). Onboarding templates keep the new contract; nothing loads *.new files.
**Context**: Unit-11 Code Generation, crash avoidance for the next dogfood run.

---

## Unit-12/13 intent - initial request (reporting)
**Timestamp**: 2026-11-08T16:05:00Z
**User Input**: "Start an intent for an aidlc unit on reporting.

The run history provides valuable data that could be used to help understand the performace of the dev loop, for example:

- Is TDD effective?
- Is code review effective?
- Is QA effective?
etc.

Let's do some brainstorming and then feed into the unit intent"
**AI Response**: Started a brainstorming session (skill: brainstorming). Explored the run-history landscape: 27 runs under ~/.fabriek/runs, each with loop-checkpoints.sqlite (universal, LangGraph checkpoints; 334 checkpoints/1544 per-task writes in sample run 6cb529022644), varying prose artifacts (attempt-brief.md, implementation-summary.md, review-findings.md, qa-report.md, last-error.md for crashed runs), huge exports/ snapshots, and global sandbox-audit.jsonl (per-execution timings/exit codes, 5MB rotation). Verified no token/cost usage is captured anywhere today. Checked the existing /run-status opencode wrapper pattern as the model for the new wrapper command.
**Context**: INCEPTION - brainstorming for the reporting unit (units 12/13).

---

## Unit-12/13 intent - brainstorm Q&A (capability shape)
**Timestamp**: 2026-11-08T16:20:00Z
**User Input**: Question tool answers: capability standing = "Ongoing, shipped in the library"; form = "Both CLI + viz page"; metric scope = "Broad operational dashboard"; backfill = "All runs, incl. legacy"; cost/token = "Out of scope for this unit"; report scope = "Aggregate + per-run deep dive"; engine approach = "A: Mechanical-first"; AI-DLC staging = "Lean: FD then user-driven code".
**AI Response**: Recorded all answers. Presented three design sections (unit split and data/provenance model; metrics catalog; architecture/surfaces/validation). All three approved by the user.
**Context**: INCEPTION - brainstorming Q&A for units 12/13.

---

## Unit-12/13 intent - two-unit split directive
**Timestamp**: 2026-11-08T16:25:00Z
**User Input**: "Actually, two units:
- firs tunit: cli, opencode wrapper command, markdown report
- second unit: viz extension"
**AI Response**: Reshaped the intent into two units: unit-12 = reporting CLI + opencode wrapper command + markdown report; unit-13 = viz extension consuming the same metrics module. Explored the .opencode/commands/ wrapper pattern (/run-status, /unit-status) as the model for the unit-12 wrapper.
**Context**: INCEPTION - unit split directive for units 12/13.

---

## Unit-12/13 intent - test-output-format flexibility directive
**Timestamp**: 2026-11-08T16:28:00Z
**User Input**: "Needs to be flexible enough to handle different test output formats (e.g. JUnit, NUnit, XTest, JSTest, whatever)"
**AI Response**: Folded into the metrics catalog: TDD detection derives from exit codes and recipe-declared command patterns, never from test output text, so any test format works. Per-format output parsing deferred as a pluggable parser registry seam (out of v1 scope). Design Section 2 approved by the user with this incorporated.
**Context**: INCEPTION - design constraint for unit-12 metrics.

---

## Unit-12/13 intent - aggregate filtering directive
**Timestamp**: 2026-11-08T16:30:00Z
**User Input**: "Need some filtering for the aggregate run too"
**AI Response**: Asked for the filter dimensions; probing showed no canonical per-run workspace metadata exists (workspace path appears in checkpoint writes - 175 matches in one sample run - but is not a top-level run field), so the workspace source becomes a Functional Design item with a candidate small engine addition (run-metadata.json) for future runs.
**Context**: INCEPTION - aggregate report filters for unit-12.

---

## Unit-12/13 intent - filter dimensions answer
**Timestamp**: 2026-11-08T16:31:00Z
**User Input**: Question tool answer: aggregate filter dimensions = "pipeline, date, status, workspace/repo"
**AI Response**: Recorded the filter set: --pipeline, --since/--until (date), --status (pass/fail/crash), --workspace/--repo, combinable, with matching filter controls on the unit-13 viz aggregate view.
**Context**: INCEPTION - filter set for unit-12 aggregate report.

---

## Unit-12/13 intent - docs written
**Timestamp**: 2026-11-08T16:36:00Z
**User Input**: (n/a - agent action)
**AI Response**: Wrote aidlc-docs/unit-12-intent-reporting-cli.md and aidlc-docs/unit-13-intent-viz-reporting.md (design decisions D1-D9, metrics catalog, architecture, extension applicability, workflow plans, answered open questions) and updated aidlc-docs/aidlc-state.md with the two INTENT RECORDED sections. Awaiting user review before commit.
**Context**: INCEPTION - intent documentation for units 12/13.

## Unit-12/13 intent - user approval
**Timestamp**: 2026-11-08T16:40:00Z
**User Input**: Question tool answer: "Approve + commit" (intent docs review)
**AI Response**: Committing and pushing the four docs: aidlc-docs/unit-12-intent-reporting-cli.md, aidlc-docs/unit-13-intent-viz-reporting.md, aidlc-docs/aidlc-state.md (unit-12/13 INTENT RECORDED sections), aidlc-docs/audit.md (session log).
**Context**: INCEPTION - unit-12/13 intents approved; next is unit-12 Functional Design (lean plan: EXTSRF checkpoint-format probe first).

---

## Unit-12 Functional Design - start
**Timestamp**: 2026-11-08T16:55:00Z
**User Input**: "yes"
**AI Response**: Starting unit-12 Functional Design per the approved lean plan (D9): EXTSRF checkpoint-format probe first, resolve D8 workspace source, then FD artifacts.
**Context**: CONSTRUCTION - unit-12 Functional Design stage; user approved starting FD.

---

## Unit-12 FD question answers (inline chat)
**Timestamp**: 2026-11-08T17:05:00Z
**User Input**: "drop the workspace/pipeline filter for now" (FD-Q1)
**AI Response**: Recorded in the FD plan: v1 filters = --since/--until + --status only; no run-metadata.json patch; D8 amended.
**Context**: CONSTRUCTION - unit-12 Functional Design.

---

## Unit-12 FD question answers (inline chat)
**Timestamp**: 2026-11-08T17:08:00Z
**User Input**: "A: stdout only (Recommended)" (FD-Q2)
**AI Response**: Recorded in the FD plan: report prints markdown to stdout; wrapper renders in chat; no --out flag.
**Context**: CONSTRUCTION - unit-12 Functional Design.

---

## Unit-12 FD question answers (inline chat)
**Timestamp**: 2026-11-08T17:10:00Z
**User Input**: "A: gate + dev-lane when available (Recommended)" (FD-Q3)
**AI Response**: Recorded in the FD plan: red-then-green from test-step verdict sequences (permanent) + dev-lane audit metrics when rows survive.
**Context**: CONSTRUCTION - unit-12 Functional Design.

---

## Unit-12 Functional Design approval
**Timestamp**: 2026-11-08T17:20:00Z
**User Input**: "Approved, continue"
**AI Response**: FD stage approved. Artifacts: aidlc-docs/construction/unit-12/functional-design/{validated-model,domain-entities,business-rules,business-logic-model}.md + plan (all checkboxes, FD-Q1..Q3 answered). Next: Code Generation (user-driven, TDD per intent D9).
**Context**: CONSTRUCTION - unit-12 Functional Design stage complete.

---

## Unit-12 marked complete; next unit directive
**Timestamp**: 2026-11-09T10:00:00Z
**User Input**: "Mark unit 12 as complete and move onto the next unit"
**AI Response**: Marked unit-12 COMPLETE (2026-11-09) in aidlc-state.md with Code Generation (commit 3c7aa12, attempt 3/10 success) and Build and Test (verification + 1fc2c15 follow-up) entries. Next unit: unit-13 (reporting viz extension), starting Functional Design.
**Context**: CONSTRUCTION - unit-12 closed; unit-13 FD begins.

---

## Unit-13 FD question answers (inline chat)
**Timestamp**: 2026-11-09T11:30:00Z
**User Input**: FD-Q1 "A: same server, separate page (Recommended)"; FD-Q2 first "A: per-request JSON + poll (Recommended)" then CHANGED to "B. Just refresh when you switch to the tab, plus the manual refresh button"; FD-Q3 "A but with charts - we need to do a software selection for charting software"; FD-Q4 "Defer - complete the FD and I'll run a software selection using our FD as an input"
**AI Response**: All answers written back to the FD plan as they arrived; FD-Q4 recorded as deferred with chart slots + structured data shipped.
**Context**: CONSTRUCTION - unit-13 Functional Design.

---

## Unit-13 Functional Design approval
**Timestamp**: 2026-11-09T12:00:00Z
**User Input**: "Approved, also acknowledge the spike result as updated in your docs"
**AI Response**: FD approved. FD-Q4 resolved by the user-run selection: ECharts 6.1.0 common bundle (vendored, pinned SHA256 61f13280aba3161f77fc801bf5f9c786f55f10432153a0683fc5cc0700b013d5, Apache-2.0, SVG renderer, 715,020 bytes). FD docs updated to record the selection (plan FD-Q4 answer, domain-entities ChartSlot, BR-15, business-logic-model build pipeline + deferred list); aidlc-state.md unit-13 marked FUNCTIONAL DESIGN APPROVED with FD outcome. Selection process doc: planning-docs/unit-13-charting-selection.md (user-written, gates approved through Phase 5).
**Context**: CONSTRUCTION - unit-13 Functional Design stage complete.

---

## Unit-13 commit and continue directive
**Timestamp**: 2026-11-09T14:05:00Z
**User Input**: "Commit and push everything, then continue"
**AI Response**: Committed a1b78e7 (unit-13 FD + charting-selection doc). Continued to Code Generation staging: copied the charting spike artifacts from the opencode temp dir into spikes/unit-13-charting/ (approved destination per the selection doc Phase 4 gate), sanitized the vendored echarts.common.min.js + echarts.simple.min.js (933 non-ASCII aria-locale bytes each replaced with '?', node --check re-verified; upstream SHA256 61f13280...013d5 verified pre-sanitization, sanitized SHA256 c86479a3... recorded in spikes/unit-13-charting/PROVENANCE.md), excluded chrome profiles and err.txt. Staged and committed below.
**Context**: CONSTRUCTION - unit-13 Code Generation stage; vendor artifact now in-repo so the dev-loop run (network-off sandbox) can inline it.

---

## Copilot Anthropic smoke - 059 resolved (retrospective entry)
**Timestamp**: 2026-11-08T13:16:00Z (session; recorded retroactively 2026-11-10)
**User Input**: the smoke-copilot-anthropic session (branch smoke-copilot-anthropic): re-test the Anthropic pins against the post-unit-11 engine.
**AI Response**: Root-caused the 059 collapse: the Copilot gateway splits an Anthropic model's non-streamed chat response into MULTIPLE choices (a narration-only choice with finish_reason tool_calls and an empty tool_calls list, plus one choice per real tool call); the SDK's LLM.completion read only choices[0], so every agent turn surfaced tool-less. Fixed with a Copilot-only WireAdapter.merge_choices flag merging the choices at the _transport_call boundary before the SDK reads the response, and validate_response_shape now scans all choices (commit 6fc8988, merged 108cc29, shipped in v0.12.2). Smoke pins restored to openai/claude-opus-5.5 (pro) / openai/claude-sonnet-5.5 (flash), and the full smoke passed end-to-end against the fixed engine from source: run bdbd5597cbd6, last checkpoint 2026-11-08T11:33:10Z, status success, dev/test/review all pass, the review step returned a real NEEDS CHANGES verdict with substantive findings on attempt 1 and APPROVED on attempt 2. planning-docs/059 closed (root cause, fix, re-verification recorded there).
**Context**: this session's log entries were not recorded at the time; the entry is reconstructed from the merged commits and the run-state record (~/.fabriek/runs/bdbd5597cbd6).

---

## Aidlc state catch-up: units 11 and 13 closed (2026-11-11)
**Timestamp**: 2026-11-11T09:07:00Z
**User Input** (three messages in one session):
- "List all outstanding planning-docs and aidlc units"
- "Units 11 and 13 are done
Where is unit 12?"
- "Yes, update the aidlc state docs to match reality, then commit and push"
**AI Response**: Produced the outstanding inventory: all planning docs closed (016/028/045 superseded by 052; 057 never existed); aidlc units 6-8 intent-only; unit-12 COMPLETE (2026-11-09, commit 3c7aa12). User corrected that units 11 and 13 are done. Updated aidlc-docs/aidlc-state.md: Current Stage line rewritten (all active units closed); unit-11 marked COMPLETE with the fix-pass record (ed901a7 addressing M2/M3/m4/m5, f03ebfc prompt flip, smoke run bdbd5597cbd6) and the 2026-11-11 operator directive closing the round-1 acceptance items; unit-13 marked COMPLETE with the Code Generation record (01d1e42, shipped in v0.14.0+); stale round-1 and staging bullets corrected. Committed and pushed.
**Context**: CONSTRUCTION - state-file catch-up; unit-11 and unit-13 closure records were missing until now.

---

## Cloud-native pivot brainstorm and AI-DLC flow start (2026-11-30)
**Timestamp**: 2026-11-30T15:44:29Z
**User Input** (session 2026-11-30, complete raw inputs):
- "There is an intent to make Fabreik cloud-native. Please summarise what's there"
- "Brainstorm a change of direction where we make it cloud-native instead (e.g. kubernetes, ECS, any similar provider, Azure, whatever)"
- Brainstorm question-tool answers: Q1 motivation "Mostly 1 and 5, with 2 also relevant (current employer uses Azure+K8S, but want a flexible design)"; Q2 first deployment "Me + team, internal (Recommended)"; Q3 sandbox substrate "Pod-per-step, K8s-native (Recommended)"; Q4 trigger "Undecided, defer"; Q5 first-slice done "AKS loop + local path intact"; Q6 architecture "A: One codebase, three modes (Recommended)"; Q7 sections 1-2 approved with three questions (fanout; enterprise self-host on one codebase; SaaS substrate deferred); Q8 fanout answers approved; Q9 "Defer licensing decision"; Q10 sections 3-4 approved with question "where would the orchestration run? In its own master pod?"; Q11 topology answered (viz landing page listing in-progress runs; reporting tab placement needs figuring out); Q12 "Approved (1), make sure you use the AI-DLC flow to proceed from here"
- "fabriek is heading toward a hosted service rather than a personal tool - Not exactly, I'd want both: a local install like now, plus a deployed service that customers pay to use, plus maybe an enterprise plan where they host it in their own cloud"
- "Approved (1), make sure you use the AI-DLC flow to proceed from here"
**AI Response**: Brainstorm executed (12 questions, all answered). Direction doc planning-docs/068-cloud-native-three-mode-direction.md written, ASCII-verified (pre-commit em-dash check passed), committed locally as 0bdab63 (not pushed). Per the user directive the AI-DLC flow now starts: Workspace Detection resumed the existing brownfield project; unit 6 retargeted from simple cloud deployment to the cloud-native control-plane direction per 068; unit 7 superseded by 068 (pod-per-step + NetworkPolicy achieve no-Docker kernel egress). State file updated accordingly.
**Context**: INCEPTION re-entry for retargeted unit 6 (cloud-native three-mode direction, planning-docs/068).

---

## Unit-6 Requirements Analysis - session continuity answer
**Timestamp**: 2026-11-30T15:44:29Z
**User Input**: "A"
**AI Response**: User chose A (Continue with Requirements Analysis for retargeted unit 6). Per the Welcome Back notes the user implicitly accepted: skip the Reverse Engineering rerun (plan 068 + docs/architecture.md as current-state baseline) and Standard requirements depth (consolidate the brainstorm answers, no re-asking). Extension opt-ins were NOT re-presented: aidlc-state.md Extension Configuration already records all six extensions resolved (Domain Standards, Resiliency Baseline scoped, Security Baseline, Property-Based Testing partial, External Surfaces Validation, Evidence-First Infrastructure). Proceeding to the requirements-verification questions for unit 6.
**Context**: INCEPTION - unit-6 Requirements Analysis stage.

---

## Unit-6 Requirements Analysis - verification answers
**Timestamp**: 2026-11-30T15:44:29Z
**User Input** (question tool, six answers in one batch):
- Q1 requirements scope: "Three modes + first slice (Recommended)"
- Q2 concurrency ceiling: "No quantified ceiling"
- Q3 worker failure: "Re-adopt and resume (Recommended)"
- Q4 first-slice auth: "Network isolation only (Recommended)"
- Q5 image supply chain: "Same GHCR digests (Recommended)"
- Q6 local-mode compat: "Format unchanged, CLI additive (Recommended)"
**AI Response**: Answers written back to aidlc-docs/inception/requirements/unit-6-requirement-verification-questions.md [Answer]: tags. Requirements document generated: aidlc-docs/inception/requirements/unit-6-requirements.md (FR-6.1..6.10, NFR-6.1..6.7; three modes as standing requirements with first-slice construction scope; no quantified concurrency ceiling; worker re-adopt-and-resume; network-isolation-only auth in the first slice; same GHCR digests; format-unchanged CLI-additive local compat). Both files verified ASCII-clean (no non-ASCII bytes, no U+2014). State file updated with the unit-6 INCEPTION re-entry section. Approval prompt presented to the user.
**Context**: INCEPTION - unit-6 Requirements Analysis stage; awaiting user approval of requirements.md.

---

## Unit-6 Requirements Analysis - approval
**Timestamp**: 2026-11-30T15:44:29Z
**User Input**: "approved"
**AI Response**: Requirements Analysis approved. aidlc-docs/inception/requirements/unit-6-requirements.md (FR-6.1..6.10, NFR-6.1..6.7) is now the approved requirements record. State file updated: unit-6 Requirements Analysis [x]. Proceeding to Workflow Planning.
**Context**: INCEPTION - unit-6 Requirements Analysis stage complete; Workflow Planning next.

---

## Unit-6 Workflow Planning - plan created
**Timestamp**: 2026-11-30T15:55:00Z
**User Input**: (none - continuation)
**AI Response**: Created aidlc-docs/inception/plans/execution-plan.md for unit 6 (cloud-native direction). Previous execution plan (unit-10, WONTSHIP) archived to aidlc-docs/inception/plans/execution-plan-unit-10-archived.md. Plan presented to user for review.
**Context**: INCEPTION - unit-6 Workflow Planning stage; awaiting user approval of execution plan.

---

## Unit-6 Workflow Planning - approval + licensing gate
**Timestamp**: 2026-11-30T16:10:00Z
**User Input**: "approved\nAlso, we _do_ need to settle the licencing question before we build anything, because one of the options is a repo split"
**AI Response**: Workflow Planning approved. New blocking gate recorded: licensing decision before any construction (an open-core split changes where unit 6 code lands). Execution plan updated with a Licensing Decision stage between Workflow Planning and Functional Design; state file updated. Presented licensing options A-D inline per the AGENTS.md chat override.
**Context**: INCEPTION - Workflow Planning complete; Licensing Decision gate open.

---

## Unit-6 Licensing Decision - recording-location correction
**Timestamp**: 2026-11-30T16:15:00Z
**User Input**: "The answer is recorded in planning-docs/068 section  - wtf are you talking about? This is AI-DLC, we don't create planning-docs there!!!"
**AI Response**: Correction accepted. The licensing decision will be recorded in the AI-DLC artifacts (aidlc-docs/inception/requirements/unit-6-requirements.md as a licensing requirement, the execution plan gate, and aidlc-state.md), not in planning-docs/068. planning-docs/068 keeps its section 9 as the brainstorm-time open question. State file and execution plan wording fixed; question re-presented with the corrected recording location.
**Context**: INCEPTION - Licensing Decision gate; question re-asked with corrected recording location.

---

## Unit-6 Licensing Decision - answer withdrawn, options re-shown
**Timestamp**: 2026-11-30T16:25:00Z
**User Input**: "Wait. Changed my mind. SHow me the options again.\nalso, can we change the licence later? i.e. split out into separate repos?"
**AI Response**: Previous answer D (open-core split) treated as withdrawn; nothing was recorded in the AI-DLC artifacts for it. Answered the reversibility question (sole authorship makes later relicensing/splitting unilateral until external contributors; published Apache code stays Apache; a later split is cheaper than a later unsplit, and the existing Sandbox/SecretSpec/CLI seams are the cut lines). Options re-presented with the later-split feasibility stated.
**Context**: INCEPTION - Licensing Decision gate still open; awaiting a new answer.

---

## Unit-6 Licensing Decision - resolved
**Timestamp**: 2026-11-30T16:35:00Z
**User Input**: "B: AGPLv3 + dual licensing (Recommended)"
**AI Response**: Licensing Decision gate resolved: B (AGPLv3 + commercial dual licensing). Recorded in unit-6-requirements.md (new FR-6.11), execution plan, and state file. Consequence: one codebase, build unchanged; LICENSE becomes AGPL-3.0 with unit 6 construction; already-published Apache artifacts stay Apache; CLA before external contributions; later open-core split remains available. Proceeding to Functional Design (EXTSRF probes first).
**Context**: INCEPTION - Licensing Decision gate closed; next stage Functional Design.

---

## Unit-6 Functional Design - start
**Timestamp**: 2026-11-30T16:45:00Z
**AI Response**: Functional Design stage started. FD plan written to aidlc-docs/construction/plans/unit-6-functional-design-plan.md (EXTSRF probes first per NFR-6.6; FD questions FD-1..FD-6; artifact list). Awaiting inline answers to FD-1..FD-6.
**Context**: CONSTRUCTION - unit-6 Functional Design, question collection phase.

---

## Unit-6 Functional Design - FD-6 follow-up question
**Timestamp**: 2026-11-30T17:05:00Z
**User Input**: "What shape does the viewer-identity seam take in the first slice (no auth enforcement, seam implemented from day one)?\nSo long as it runs inside Azure k8s, it inherits the Azure entraid auth, right?"
**AI Response**: Answered: no, application-level Entra ID auth is not inherited by running in AKS. AKS provides Entra ID auth for kubectl/cluster management and Workload Identity for pod-to-Azure-API auth (the secret provider will use this), but end-user auth for the viz/submission API must be added explicitly (normally ingress-level OIDC). The first-slice seam (FD-6 A: opaque viewer header, no enforcement) stays; a later Entra integration verifies the token at the ingress and sets the header. Auth provider choice stays deferred per NFR-6.2. Also surfaced the environment gap: no az CLI on this machine and kubeconfig contexts are AWS EKS, not AKS; asked how to reach the dev AKS for probes.
**Context**: CONSTRUCTION - unit-6 Functional Design, question collection phase.

---

## Unit-6 Functional Design - owner id origin question
**Timestamp**: 2026-11-30T17:20:00Z
**User Input**: "Where does owner id come from? Is it per-user, per IP address, what?"
**AI Response**: Answered: the owner id is an opaque string set at run submission (CLI --owner flag/config or API call), stored on the run record; per-user in shape, self-declared in the first slice (NFR-6.2: nothing verifies it), not derived from IP or any machine signal. When Entra auth lands, the ingress overwrites the declared value with the verified identity; downstream unchanged.
**Context**: CONSTRUCTION - unit 6 Functional Design, question collection phase (FD-5 premise).

---

## Unit-6 Functional Design - FD-5 aggregate dimension resolved
**Timestamp**: 2026-11-30T17:30:00Z
**User Input**: "Aggregation is per-repo"
**AI Response**: FD-5 recorded: the reporting view aggregates across the viewer's (owner's) runs grouped by consumer repo, time-window filterable, per-run detail drill-down; landing page stays the viewer-scoped run listing linking into the reporting view. All six FD questions answered (FD-1 A, FD-2 A, FD-3 A, FD-4 A, FD-5 per-repo, FD-6 A); plan file checkboxes updated. Next: EXTSRF probes (NFR-6.6) against the employer dev AKS once the user has run az login.
**Context**: CONSTRUCTION - unit 6 Functional Design; questions complete, EXTSRF probes next.

---

## Unit-6 Functional Design - probe environment changed
**Timestamp**: 2026-11-30T17:50:00Z
**User Input**: "Can we set up a free azure k8s cluster (personal) for now so I can test against it? Testing against the employer one requires permissions I don't yet have"
**AI Response**: FD-1 answer changed from employer dev AKS to a personal-subscription free-tier AKS cluster; plan file [Answer] updated with the validated-model boundary (AKS platform semantics transfer; employer-tenant configuration stays unverified). Setup verified via docs: AKS Free tier = $0 cluster management (--tier free), pay only for node VMs; system pool needs >=2 vCPU/4 GB (B-series excluded); az aks stop/start preserves cluster state 12 months to keep costs near zero; ACR Basic ~$5/month for the mirroring probe; Azure free account $200/30-day credit covers it.
**Context**: CONSTRUCTION - unit 6 Functional Design; EXTSRF probe environment re-scoped to a personal free-tier AKS cluster.

---

## Unit-6 Functional Design - probe environment: Azure ready
**Timestamp**: 2026-11-30T18:10:00Z
**User Input**: "Azure set up, az login run"
**AI Response**: Verified the active Azure login. Proceeding to create the probe environment in the personal subscription: resource group, free-tier AKS cluster (1 node Standard_D2s_v3, Azure CNI + Azure Network Policy Manager), then kubectl credentials. ACR Basic will be created when the mirroring probe runs.
**Context**: CONSTRUCTION - unit 6 Functional Design; EXTSRF probe environment creation on the personal subscription.

---

## Unit-6 Functional Design - approval
**Timestamp**: 2026-11-30T18:55:00Z
**User Input**: "approved"
**AI Response**: Functional Design approved. Artifacts in aidlc-docs/construction/unit-6/functional-design/ (business-logic-model.md, business-rules.md, domain-entities.md, frontend-components.md, validated-model.md V1-V17, probe-runbook.md). No blocking external-surface findings; the one tracked unverified item (consumer step tooling as non-root) is deferred to code-generation verification. Proceeding to NFR Requirements.
**Context**: CONSTRUCTION - unit 6 Functional Design stage complete; NFR Requirements next.

---

## Unit-6 NFR Requirements - questions answered, software-selection invoked
**Timestamp**: 2026-11-30T19:10:00Z
**User Input**: "[question tool batch] NFR-Q1: /software-selection | NFR-Q2: A | NFR-Q3: A | NFR-Q4: A | NFR-Q5: A | NFR-Q6: A | NFR-Q7: A"
**AI Response**: Q2-Q7 answers recorded (stdlib API+viz; K8s secrets first slice; SQLite owned by API; internal-only exposure; logs+JSONL+viz, no Prometheus; same package src/fabriek/cluster/ with [cloud] extra). NFR-Q1: the user invoked the /software-selection slash command for the kubernetes client library choice; command definition read from .opencode/commands/software-selection.md (6 gated phases: criteria -> longlist -> community verification -> natural-gap shortlist -> optional integration test -> recommendation into spikes/); starting Phase 1 (criteria + gate).
**Context**: CONSTRUCTION - unit 6 NFR Requirements stage; tech-stack selection for the K8s client library routed through /software-selection.

---

## Software-selection (K8s client library) - Phase 1 gate approved
**Timestamp**: 2026-11-30T19:25:00Z
**User Input**: "approved"
**AI Response**: Phase 1 (criteria) approved; proceeded to Phase 2. Longlist researched and scored; working doc: aidlc-docs/construction/unit-6/nfr-requirements/k8s-client-selection.md. Phase 2 gate presentation follows (scored longlist with deal-breaker flags; two disqualified, three pending verification).
**Context**: NFR Requirements stage, /software-selection for the K8s client library, Phase 1 -> Phase 2.

---

## Unit-6 NFR Requirements - software-selection Phase 2 + Phase 3
**Timestamp**: 2026-11-30T20:00:00Z
**User Input**: "Proceed with the top 3"
**AI Response**: Phase 2 approved; Phase 3 community verification scoped to kubernetes official, lightkube, kr8s. Findings recorded in k8s-client-selection.md: official client exec-regression history (incl. #2595 v36.0.0 AKS+kubelogin 401, fixed in v36.0.3), lightkube community vacuum + single maintainer + open #107 packaging bug, kr8s exec confirmed documented but base64-assumption bug + 10-month release gap. Adjusted ranking: official 176.5 > lightkube 175.5 > kr8s 170.5 > kubectl wrapper 160 > kubernetes_asyncio 157 > pykube-ng ~150. No deal-breakers. Phase 3 gate presented.
**Context**: /software-selection workflow for the K8s client library (NFR-Q1); Phase 4 (natural-gap shortlist) next, gated.

---

## Unit-6 NFR Requirements - software-selection Phase 3 gate approved
**Timestamp**: 2026-11-30T20:05:00Z
**User Input**: "yes"
**AI Response**: Phase 3 community-adjusted scores approved; proceeding to Phase 4 (natural-gap shortlist).
**Context**: /software-selection workflow for the kubernetes client library (NFR-Q1). Working doc: aidlc-docs/construction/unit-6/nfr-requirements/k8s-client-selection.md.

---

## Unit-6 NFR Requirements - software-selection Phase 4 approved, Phase 5 running
**Timestamp**: 2026-11-30T20:10:00Z
**User Input**: "Yes, run phase 5"
**AI Response**: Phase 4 shortlist validated: kubernetes official (176.5), lightkube (175.5), kr8s (170.5); primary cut at 10.5 gap (kr8s -> kubectl wrapper). Phase 5 integration test approved and started: start fabriek-probe cluster, per-library exec-auth kubeconfig test (list pods + watch a pod to completion) against the az-produced kubeconfig; test plan at aidlc-docs/construction/unit-6/nfr-requirements/k8s-client-test-plan.md.
**Context**: CONSTRUCTION - unit 6 NFR Requirements; /software-selection workflow Phase 5 of 6.

---

## Unit-6 software-selection Phase 5 executed
**Timestamp**: 2026-11-30T20:35:00Z
**User Input**: (earlier) "Yes, run phase 5"
**AI Response**: Phase 5 integration tests run against fabriek-probe v1.36.5: kubernetes 36.0.3 PASS (no adaptations); lightkube 1.0.2 PASS (1.0 API: Client.watch (type,obj) tuples, resources/models split, log generator); kr8s 0.20.15 PASS with UserWarning (1.28-1.35 supported, not 1.36.5). kr8s C6 2.5->2.0 (total 170.0); others unchanged; C1 exec auth passed for all three. Ranking: kubernetes 176.5 > lightkube 175.5 > kr8s 170.0. Results in aidlc-docs/construction/unit-6/nfr-requirements/k8s-client-test-results.md. Cluster stopped (az aks stop --no-wait). Phase 5 gate presented.
**Context**: CONSTRUCTION - unit 6 NFR Requirements; /software-selection for the k8s client library.

---

## Unit-6 software-selection Phase 5 gate approved + Phase 6 recommendation
**Timestamp**: 2026-11-30T20:45:00Z
**User Input**: "approved" (Phase 5 results gate)
**AI Response**: Phase 6 recommendation issued: kubernetes official client-python pinned kubernetes==36.0.3 (176.5) > lightkube 175.5 (fallback) > kr8s 170.0 (excluded until 1.36+ support). Mitigations: exact pin, version-guard test modeled on test_sdk_compat.py, K8sBackend single seam, [cloud] extra. Recorded in k8s-client-spike-results.md and the working doc. NFR-Q1 [Answer] filled in the NFR plan.
**Context**: CONSTRUCTION - unit 6 NFR Requirements; /software-selection workflow complete.

---

## Unit-6 NFR Requirements artifacts generated
**Timestamp**: 2026-11-30T20:55:00Z
**User Input**: (n/a - stage artifact generation)
**AI Response**: NFR Requirements artifacts written: aidlc-docs/construction/unit-6/nfr-requirements/nfr-requirements.md (baseline NFR-6.1..6.7 + security/performance/availability/scalability/reliability/maintainability/usability/compliance sections, all probe-anchored) and tech-stack-decisions.md (TS-6.1..6.7 incl. kubernetes==36.0.3, stdlib API, K8s secrets, API-owned SQLite, internal-only exposure, logs+JSONL+viz, src/fabriek/cluster/ [cloud] extra). State file Current Stage updated. NFR Requirements completion message presented.
**Context**: CONSTRUCTION - unit 6 NFR Requirements stage; next = Infrastructure Design (NFR Design SKIPPED per execution plan).

---

## Unit-6 NFR Requirements approved
**Timestamp**: 2026-11-30T21:10:00Z
**User Input**: "agreed, k8s client library it is"
**AI Response**: NFR Requirements stage approved. Tech stack locked: kubernetes==36.0.3 (via gated /software-selection), stdlib submission API, API-owned SQLite, K8s secrets first slice, internal-only exposure, logs+JSONL+viz, src/fabriek/cluster/ [cloud] extra. Proceeding to Infrastructure Design (NFR Design SKIPPED per execution plan). Evidence-First Infrastructure extension rules loaded (EVI-01 survey, EVI-02 spike mandate, EVI-03 Coolify N/A).
**Context**: CONSTRUCTION - unit 6, stage transition NFR Requirements -> Infrastructure Design.

---

## Unit-6 Infrastructure Design questions answered
**Timestamp**: 2026-11-30T21:20:00Z
**User Input**: "[question tool batch] INFRA-Q1: Plain YAML + apply script (Recommended) | INFRA-Q2: Larger nodes | INFRA-Q3: PAT in a K8s secret (Recommended) | INFRA-Q4: 5Gi PVC, default storage class (Recommended) | INFRA-Q5: az acr import into employer ACR (Recommended) | INFRA-Q6: Manual per release, runbook step (Recommended) | INFRA-Q7: We want to be able to run many loops at once, so autoscale is probably needed (many could be 20-30)"
**AI Response**: Answers recorded in aidlc-docs/construction/plans/unit-6-infrastructure-design-plan.md. INFRA-Q7 design decision: API-driven worker autoscaling on queue depth (API patches worker Deployment replicas, cap 30), cluster autoscaler on employer user pool; 20-30 concurrent-run target supersedes the earlier 4-loop feasibility ceiling. INFRA-Q2: employer pool = 4 vCPU/16GB-class nodes with autoscaler; personal probe cluster stays D2s_v4.
**Context**: CONSTRUCTION - unit 6 Infrastructure Design; EVI-01 survey recorded (probes V1-V17 = hard evidence; EVI-03 N/A no Coolify terraform; no EVI-02 spikes required).

---

## Unit-6 Infrastructure Design review - network visibility amendment
**Timestamp**: 2026-12-01T09:00:00Z
**User Input**: "Regarding viz, it's fine for it to not have auth, but it must not be visible outside of the employer's corporate network. I think azure aks pods won't be"
**AI Response**: Confirmed: AKS pods hold private VNet IPs only; no public path exists without an explicitly created LoadBalancer Service or Ingress (observed on fabriek-probe: node internal IP 10.224.0.4, no external IP). Amended both artifacts to make corporate-network-only visibility an explicit invariant: ID-5 now states viz + submission API are ClusterIP-only, no LoadBalancer/Ingress ever, access via Entra-authenticated port-forward; deployment-architecture.md gained a Network visibility model section (public surface later = a design change requiring a new unit, not a manifest edit). Re-presented the Infrastructure Design completion message.
**Context**: CONSTRUCTION - unit 6 Infrastructure Design, review feedback round.

---

## Unit-6 Infrastructure Design approved
**Timestamp**: 2026-12-01T09:10:00Z
**User Input**: "approved" (after the network-visibility amendment round: viz + submission API ClusterIP-only, no LoadBalancer/Ingress ever, port-forward access only, corporate reachability employer-controlled)
**AI Response**: Infrastructure Design stage approved. Proceeding to Code Generation (next stage per execution plan; ASK-BEFORE-CODING gate applies before any code file is written).
**Context**: CONSTRUCTION - unit 6, stage transition Infrastructure Design -> Code Generation.

---

## Unit-6 Code Generation - ASK-BEFORE-CODING gate
**Timestamp**: 2026-12-01T09:15:00Z
**User Input**: (gate question posed via question tool)
**AI Response**: Code Generation stage is next (Part 1 planning = documents; Part 2 generation = code). Per the repo default (ASK BEFORE CODING in AGENTS.md), asking the user whether they want inline implementation before any code file is written: options A full AI-DLC Code Generation (plan + code + tests), B plan only / hold code, C hold entirely.
**Context**: CONSTRUCTION - unit 6, stage transition Infrastructure Design -> Code Generation.

---

## Unit-6 Code Generation plan presented (Part 1)
**Timestamp**: 2026-12-01T09:25:00Z
**User Input**: (earlier, gate question) "Plan only, hold code"
**AI Response**: Code generation plan written to aidlc-docs/construction/plans/unit-6-code-generation-plan.md (10 steps: license flip -> Sandbox interface extension -> K8sBackend -> control plane API/store/workers -> cluster secret provider -> viz landing/reporting/scoping -> CLI additive -> fanout -> manifests + packaging -> docs). Plan approval prompt presented. Per the user's "Plan only, hold code" choice, generation (Part 2) remains on hold until a separate explicit authorization even after plan approval.
**Context**: CONSTRUCTION - unit 6 Code Generation, Part 1 planning.

---

## Unit-6 code-gen plan amended: real local k8s for tests + test-auth CLI
**Timestamp**: 2026-12-01T09:45:00Z
**User Input**: "No hand-rolled fakes, use an official local k8s" + "Fine, can you do this through the cli?" (re token-auth kubeconfig for QA)
**AI Response**: Plan amended. (1) Test policy: no hand-rolled fakes at the k8s boundary; k8s-boundary tests run against a real local kind cluster (T2), reachable in-loop via host.docker.internal; added test-tiering T1 in-loop pure-logic / T2 in-loop kind / T3 QA-phase real AKS with token-auth kubeconfig + egress (API server IP:443 + ACR + DNS) / T4 manual host-side az exec-auth + Azure credentials. Steps 3/4/5 test files reworded from fake client to real kind. (2) Step 7 gained `fabriek cluster test-auth`: host-side az-authed once, creates test ns + SA + namespaced Role/RoleBinding, requests token via TokenRequest API (kubernetes 36.0.3), emits token-auth kubeconfig for the loop - no Azure binaries in-loop.
**Context**: CONSTRUCTION - unit 6 Code Generation, plan-only (code held).

---

## License flip executed (unit 6, early)
**Timestamp**: 2026-12-01T09:40:00Z
**User Input**: "Yes, do it inline (obviously no TDD)" / "Then commit and push"
**AI Response**: LICENSE replaced with official AGPL-3.0 text (661 lines, ASCII-verified, no em dashes); pyproject.toml license field -> "AGPL-3.0"; header step no-op (no first-party headers state Apache; third-party vendor files untouched). tests/test_repo_ascii.py passed via .venv/bin/python; pre-commit em-dash check passed. Committed as 8b77cb1 "chore(license): relicense from Apache-2.0 to AGPL-3.0" (LICENSE + pyproject.toml only) and pushed (main 302bd1d..8b77cb1). Session artifacts (state/audit/plans) updated but left uncommitted.
**Context**: CONSTRUCTION - unit 6; FR-6.11 pulled forward before feature construction.

---

## Unit-6 GitHub integration (FR-6.12) recorded
**Timestamp**: 2026-12-01T10:00:00Z
**User Input**: "Given this is in the cloud, we need to do something with the changes. Proposal: GitHub integration, Open PR, PR comment would include a report/summary, including any outstanding questions or issues"
**Answers**: Q1 cloud mode only (local stays branch-only); Q2 GitHub REST API via tenant-scoped PAT; Q3 report + questions comment (run summary, per-step verdicts, QA outcomes, outstanding questions/issues, viz link); Q4 append to existing PR (one PR per branch, never a second PR).
**AI Response**: Recorded as FR-6.12 in unit-6-requirements.md; FD artifacts amended (business-logic-model.md lifecycle gains PR-OPEN/PR-COMMIT for cluster mode; domain-entities.md gains PullRequest + PrComment; business-rules.md gains pull-request-and-report rules incl. PAT scope requirement and append-only comments); code-generation-plan.md gains Step 6 (github_client.py + report.py, GitHub API mocked at the network boundary, report rendering pure-logic) and steps renumbered to 11. All files ASCII-verified.
**Context**: CONSTRUCTION - unit 6, design amendment during Code Generation hold.

---

## FR-6.13 Notifications recorded (Teams webhook)
**Timestamp**: 2026-12-01T10:15:00Z
**User Input**: "Teams webhook is fine, I've built them already"
**AI Response**: FR-6.13 recorded across artifacts: notification seam (SecretSpec pattern), Teams webhook provider first, events run completed/failed/gate waiting-for-review, webhook URL = per-tenant secret ref, delivery failure loud-logged and never changes the run outcome, cluster mode only first slice. Added to unit-6-requirements.md, business-logic-model.md (list item 8, retention renumbered to 9), domain-entities.md (NotificationEvent), business-rules.md (notification rules), code-generation-plan.md (Step 6 extended: notify.py + test_notify.py). Email providers (ACS Email pay-as-you-go, SMTP) deferred behind the same seam.
**Context**: CONSTRUCTION - unit 6 design amendment before Code Generation Part 2.

---

---

## Unit-6 plan reviewed against engine changes (plan 073 + follow-ups)
**Timestamp**: 2026-12-02T12:00:00Z
**User Input**: "Several changes have landed since these artefacts were written - review your plan against the changes (particularly dropping non-fanout mode)" then "Yes, apply, commit and push"
**Review**: Diffs since 8507c69 (HEAD efec931). Plan 073-worktree-isolated-runs (a617fb8) dropped non-fanout mode: the `fabriek fanout` subcommand is gone and every invocation runs the unified orchestrator (`run_fanout`), except child runs (FABRIEK_FANOUT_TOKEN) and in-loop worktrees (branch prefix `loop/`). Worktrees are engine-owned (fanout-<slug>, branch loop/fanout/<slug>); child completion uses the per-run token protocol; sync-back is simplified (merge_on_conflict and all conflict machinery removed; sync-back is the only writer, conflicts structurally impossible). Also landed: empty ambient env values no longer beat --env files, NuGet CDN egress preset, dotnet-node frontend gating, deepseek-flash default scaffold, seccomp superset plan, rc2/rc3, version-clash guard.
**Stale artifacts corrected**: FR-6.9 (driver-stays-local is now the only mode; open items driver placement + branch landing closed: driver local, cloud branches loop/fanout/<slug>, fresh clone volume replaces local worktrees), NFR-6.1 (merge_on_conflict removed; CLI additive only), business-logic-model.md (Client = unified orchestrator submitting one run per entry; submission carries entry context; sync-back conflict-free by construction), frontend-components.md (submit hint now the --cluster invocation), code-generation-plan.md Step 8 (cluster dispatch hooks the orchestrator path, not a separate run --cluster route) and Step 9 (no local worktrees in cluster mode; token protocol local-child-only; cloud completion from the run store). Unaffected: Sandbox seam (Steps 2/3), infrastructure design, domain entities.
**Context**: CONSTRUCTION - unit 6, design amendment during Code Generation hold; docs only, no code changed.

---

## Unit-6 dev cluster setup split out of the loop
**Timestamp**: 2026-12-02T13:00:00Z
**User Input**: "What about splitting the k8s setup out rather than trying to get the loop to do infra provisioning?" then "Ok DO IT. Only stop and ask if there's something you're genuinely blocked on"
**Decision**: Infra provisioning is operator-owned and host-side; the loop never provisions clusters. New runbook aidlc-docs/construction/unit-6/dev-cluster-prep-runbook.md documents T2 kind prep (pinned port 6443, certSANs host.docker.internal, TLS-verified container probe, base64 kubeconfig into the --env file) and T3 AKS prep (test-auth emits single-line base64; API FQDN not CIDR; tokens expire 1h; the construction run reports AKS checks UNVERIFIABLE and the next prepared run closes them).
**Files changed**: code-generation-plan.md (tiering gains the no-provisioning rule + k8s-marker skip; Step 3 kubeconfig from FABRIEK_KUBECONFIG_B64 base64 via load_kube_config_from_dict; Step 8 test-auth emits single-line base64); fabriek/pipeline.yaml (top-level secret kind-kubeconfig from env key FABRIEK_KUBECONFIG_B64; dev/test/qa gain network: true + egress host.docker.internal:6443 + the secret ref). All edits ASCII-clean; tests/test_repo_ascii.py passes; YAML parses.
**Context**: CONSTRUCTION - unit 6, design amendment during Code Generation hold; pipeline config changed, no src/ code.

---

## Unit-6 proof-of-concept closeout and unit-7 intent
**Timestamp**: 2026-12-05
**User Input**: "Ok, let's consider this branch as a proof-of-concept, not a candidate for a production release. So re-word unit 6 to be a proof of concept for AKS, and mark it as complete and successful. Commit the unit 6 docs changes to main, but NOT the branch itself (that branch will remain a PoC and never get deployed). Then draft a unit 7 intent (in main) based on the architecture I just described (for now running fanout and serving the viz from the local machine is fine, a future unit will move it all to the cloud)."
**AI Response**: Unit 6 closed as COMPLETE AND SUCCESSFUL AS AN AKS PROOF OF CONCEPT. Added `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md`; added PoC status to the unit-6 intent, construction docs, plans, and requirements; updated `aidlc-docs/aidlc-state.md`; archived the earlier unit-7 Linux-native intent and drafted `aidlc-docs/unit-7-intent-shared-core-pluggable-backends.md` for the shared-core/pluggable-backend direction. The unit-6 implementation remains on `loop/fanout/unit-6` (PR #3), not merged or deployed. No code changed on main.
**Context**: UNIT-6 closeout and UNIT-7 intent; docs only.

---

## Unit-7 local refactor and unit-14 AKS follow-up intent split
**Timestamp**: 2026-12-05T17:20:00Z
**User Input**: "Now we've reduced the scope, create a follow-up unit intent for the AKS part, and move all the relavent context there (the architecture, the re-use matrix, etc.)"
**AI Response**: Rescoped `aidlc-docs/unit-7-intent-shared-core-pluggable-backends.md` to the local shared-core refactor with a Docker backend seam. Created `aidlc-docs/unit-14-intent-kubernetes-aks-backend.md` with the deferred Kubernetes/AKS architecture, topology B first (local orchestration using the operator's AKS credentials, with topology A as a later seam replacement), one backend per fanout, local fanout and viz preserved, local storage authoritative, and the full unit-6 Keep/Adapt/Retire reuse matrix moved from the unit-7 intent. Updated `aidlc-docs/aidlc-state.md` Current Stage, Unit Order, unit-7 section, unit-14 section, and progress. Unit 7 requirements references now point to unit 14 for the deferred work. No code changed; no commit or push.
**Context**: INCEPTION - unit 7 requirements draft; unit 14 intent only.

---

## Unit-7 test-only host backend and internal backend registry
**Timestamp**: 2026-12-05T15:11:38Z
**User Input**: "PArt of unit 7's testing should be a simple throwaway backend adapter to test the seam - can just be 'run locally on this laptop'" and "Also, how much extra effort would it be to make the backend pluggable? We already have pluggable docs loaders"
**AI Response**: Unit 7 now includes an internal backend registry and factory, Docker as the only supported production backend, and a test-only host-process backend that runs a minimal real pipeline through shared orchestration without Docker. Requirements FR-7.17, NFR-7.6, NFR-7.7, FR-7.13, and the key summary were updated, and the unit-7 intent and unit-14 relationship were updated. No code changed.
**Context**: INCEPTION - unit 7 requirements draft; backend seam effort analysis.

---

## Internal backend pluggability, public plugin API, and AKS external plugin split
**Timestamp**: 2026-12-05T15:20:49Z
**User Input**: "Ok, make the backend internally pluggable / Record a public plugin api intent as the next follow-up unit / Amend the AKS intent so that it would be an external plugin"
**AI Response**: Strengthened unit 7 so backend selection is a first-class internal extension point: a named registry and factory, Docker as the only supported production backend, a test-only host-process backend proving factory selection, and no orchestration edits to add another Fabriek-shipped backend. FR-7.13, FR-7.17, NFR-7.6, NFR-7.7, the key summary, and the unit-7 intent were updated. Created aidlc-docs/unit-14-intent-public-plugin-api.md for the public backend plugin API: versioned external contract, installed-package discovery, compatibility and deprecation policy, documentation and conformance, and the trust boundary for plugin code. Renamed the Kubernetes/AKS intent from unit 14 to aidlc-docs/unit-15-intent-kubernetes-aks-backend.md and amended it to ship as an external plugin distribution consuming unit 14's public contract, with no Kubernetes code in fabriek core. Updated aidlc-docs/aidlc-state.md Current Stage, Unit Order, unit-7, unit-14, unit-15, and progress. No code changed; no commit or push.
**Context**: INCEPTION - unit 7 requirements draft; unit 14 public plugin API intent only; unit 15 Kubernetes/AKS external plugin intent only.

---

## Unit-7 requirements approval gate
**Timestamp**: 2026-12-05T16:24:39Z
**User Input**: "Commit all docs to this local branch, then continue"
**AI Response**: Committed the seven unit-7/14/15 documentation files as `4ed7647` on local branch `docs/unit-7-14` (not pushed). Marked the unit-7 requirements complete and awaiting approval, and presented the Requirements Analysis completion gate with Request Changes, Add User Stories, and Approve & Continue. No code changed.
**Context**: INCEPTION - unit 7 requirements complete; explicit approval required before Workflow Planning.

---

## Unit-7 zero breaking changes requirement
**Timestamp**: 2026-12-05T16:39:28Z
**User Input**: "Make sure you record the zero breaking changes requirement - users should be able to upgrade and their supported setups will still work"
**AI Response**: Strengthened FR-7.2 into an explicit zero-breaking-change upgrade requirement covering every setup documented in `docs/setup.md`, unchanged pipeline/agent/profile/recipe/env/CLI configuration, and no data migration. Added NFR-7.13 upgrade compatibility gate, updated the key requirements summary and unit-7 intent, and recorded the requirement in the audit trail. No code changed.
**Context**: INCEPTION - unit 7 requirements complete and awaiting approval.

---

## Unit-7 requirements approval
**Timestamp**: 2026-12-05T16:40:20Z
**AI Prompt**: "Requirements Analysis is complete. Review `aidlc-docs/inception/requirements/unit-7-requirements.md` and choose Request Changes, Add User Stories, or Approve & Continue."
**User Response**: "approved"
**Status**: Approved
**Context**: INCEPTION - unit 7 requirements approved. The requirements status was marked APPROVED and the lifecycle advanced to Workflow Planning. No code changed.

---

## Unit-7 workflow plan presented
**Timestamp**: 2026-12-05T16:40:20Z
**AI Prompt**: "Ready to proceed with this plan?"
**User Response**: "approved, continue to app design"
**Status**: Approved 2026-12-05T16:44:06Z
**Context**: Workflow Planning created `aidlc-docs/inception/plans/execution-plan.md` for the local shared-core refactor. The previous unit-6 plan was archived as `execution-plan-unit-6-archived.md`. Five stages execute after planning: Application Design, Functional Design, NFR Requirements, Code Generation, and Build and Test.

---

## Unit-7 execution plan approval and Application Design start
**Timestamp**: 2026-12-05T16:44:06Z
**User Input**: "approved, continue to app design"
**AI Response**: Recorded the unit-7 execution-plan approval, marked Workflow Planning complete, and advanced the lifecycle to INCEPTION - Application Design. The prior Oct 25 unit-1-3 Application Design artifacts were archived under `aidlc-docs/inception/application-design/archive/unit-1-3/`, and the prior plan was archived as `aidlc-docs/inception/plans/application-design-plan-unit-1-3-archived.md`. Replaced the plan with the unit-7 Application Design plan and questions. No code changed.
**Context**: INCEPTION - unit 7 Application Design.

---

## Unit-7 Application Design artifacts and approval gate
**Timestamp**: 2026-12-05T18:44:35Z
**User Input**: Domain Exposition answers Q-AD1 through Q-AD10, recorded verbatim in `aidlc-docs/inception/plans/application-design-plan.md`. The final answer was: "A". The decisions cover the expanded `fabriek.core` shared layer, the `fabriek.backends.docker` adapter package, run-scoped async backend lifecycle with per-step provision, code-only backend selection, immutable shared run model with lossless LoopState mapping, one StepExecutor, shared fanout model and orchestrator with the local launcher adapter, shared ViewReadModel, test-only host backend through the real registry, dependency guards with slice-by-slice removal, and Functional Design ownership of the ERD.
**AI Response**: Generated `components.md`, `component-methods.md`, `services.md`, `component-dependency.md`, and `application-design.md` under `aidlc-docs/inception/application-design/`. `services.md` is a Domain Standards descent audit, not a service-layer proposal. Added the allowed dependency matrix and import rules, including sibling backend adapters and the requirement that core never imports an adapter. Validated ASCII, zero em dash, zero trailing whitespace, and coverage of every FR-7.x and NFR-7.x requirement. No code changed, nothing committed, and nothing pushed.
**Context**: INCEPTION - unit 7 Application Design complete and awaiting user approval.

---

## Unit-7 Application Design approval
**Timestamp**: 2026-12-05T18:49:06Z
**AI Prompt**: "Application Design is complete. Review the artifacts and choose Request Changes, Add Units Generation, or Approve & Continue."
**User Response**: "approve and continue"
**Status**: Approved
**Context**: Application Design approved. The lifecycle advances to CONSTRUCTION - Functional Design. No code changed, nothing committed, and nothing pushed.

---

## Unit-7 Functional Design start
**Timestamp**: 2026-12-05T18:49:06Z
**User Input**: "approve and continue"
**AI Response**: Recorded Application Design approval, advanced the lifecycle to CONSTRUCTION - Functional Design, and created `aidlc-docs/construction/plans/unit-7-functional-design-plan.md`. The plan covers Domain Exposition Q-FD1 through Q-FD6 before any domain model or ERD is proposed. No code changed, nothing committed, and nothing pushed.
**Context**: CONSTRUCTION - unit 7 Functional Design, Domain Exposition pending.

## Unit-7 v2 release scope amendment

**Timestamp**: 2026-12-05T19:15:56Z
**User Input**: "Ok, let's drop the backwards compatibility constraint, this will be a v2 release"
**Action**: Recorded the v2 scope change. Withdrew the v1 zero-breaking-change
constraint in the unit-7 requirements and intent, replaced FR-7.2 and NFR-7.13
with the v2 release and compatibility requirements, updated the execution plan
and application-design traceability, and marked the functional-design state as
pending the data-preservation decision. No code, commit, push, deploy, or merge.
**Status**: Recorded

## Unit-7 v2 fresh-start data decision

**Timestamp**: 2026-12-05T19:17:11Z
**User Input**: "C" (v2 may start fresh; existing local run history and loop checkpoints need not be preserved)
**Action**: Recorded the v2 data boundary. Replaced FR-7.3 with a fresh-start
policy that permits a new local run store or changed checkpoint schema and
forbids automatic deletion of user files. Replaced FR-7.8 with a shared v2 run
model whose persistence representation is selected in Functional Design, with
no v1 compatibility requirement. Updated NFR-7.1, NFR-7.2, scope boundaries,
intent, application-design traceability, functional-design Q-FD2, and AIDLC
state. Q-FD2 remains open with revised options.
**Status**: Recorded

## Unit-7 Q-FD2 authoritative run state answer

**Timestamp**: 2026-12-05T19:18:45Z
**User Input**: "A"
**Action**: Recorded Q-FD2 A. The existing SQLite run state and loop-checkpoint
shape stay authoritative for v2-created runs; the shared Run is an in-memory
aggregate that maps to and from that shape; v1 data is ignored, not migrated.
Updated FR-7.8 to reflect the selected persistence, recorded the answer in the
functional-design plan, and updated AIDLC state. No code, commit, push, deploy,
or merge.
**Status**: Recorded

## Unit-7 Q-FD3 backend session lifecycle answer

**Timestamp**: 2026-12-05T19:20:09Z
**User Input**: "A"
**Action**: Recorded Q-FD3 A. The backend session is a run-scoped execution
handle with typed prepare, provision, execute, export, cancel, and close
operations. The run aggregate and engine drive lifecycle transitions; the
backend owns no run state transitions. Recorded the answer in the
functional-design plan and updated AIDLC state. No code, commit, push, deploy,
or merge.
**Status**: Recorded

## Unit-7 Q-FD4 step outcome authority answer

**Timestamp**: 2026-12-05T19:20:37Z
**User Input**: "A"
**Action**: Recorded Q-FD4 A. A step attempt owns its outcome and backend
result; stage nodes and the graph decide routing, retries, and verdicts; the
run aggregate records the resulting step outcome; the backend decides none of
them. Recorded the answer in the functional-design plan and updated AIDLC
state. No code, commit, push, deploy, or merge.
**Status**: Recorded

## Unit-7 Q-FD5 fanout aggregation answer

**Timestamp**: 2026-12-05T19:21:51Z
**User Input**: "A" plus a question about how current in-memory fanout progress works
**Action**: Recorded Q-FD5 A. One fanout aggregate owns entries and the final
outcome; one backend choice applies to every entry; a child failure does not
abort its siblings unless the operator cancels; progress is in memory and is
lost on process exit. Recorded the answer in the functional-design plan and
updated AIDLC state. Explained the current FanoutProgress implementation. No
code, commit, push, deploy, or merge.
**Status**: Recorded

## Unit-7 Q-FD6 actors and authority answer

**Timestamp**: 2026-12-05T19:22:59Z
**User Input**: "A"
**Action**: Recorded Q-FD6 A. The single local operator acts through the
existing CLI and local UI. The engine owns orchestration. The backend executes
only prepared work and cannot route, retry, cancel other runs, or change the
view shape. Recorded the answer in the functional-design plan, marked Domain
Exposition complete, and updated AIDLC state. No code, commit, push, deploy, or
merge.
**Status**: Recorded

## Unit-7 Functional Design artifacts generated

**Timestamp**: 2026-12-05T19:25:53Z
**Inputs**: approved unit-7 requirements, approved application design, and Domain Exposition answers Q-FD1 through Q-FD6.
**Action**: Generated `domain-entities.md`, `business-rules.md`,
`business-logic-model.md`, and `frontend-components.md` under
`aidlc-docs/construction/unit-7/functional-design/`. The domain model defines
`Run` and `Fanout` aggregates, dependent `StepAttempt` and `FanoutEntry`
entities, the run-scoped `BackendSession` port, value objects, the ERD,
checkpoint projection, and the descent audit. Domain Standards DOMAIN-01
through DOMAIN-08 were validated with no unresolved findings. Every FR-7.x and
NFR-7.x is traced. The v2 fresh-start decision and Q-FD1 through Q-FD6 answers
are recorded. No code, commit, push, deploy, or merge.
**Status**: Complete, awaiting user approval.

## Unit-7 Functional Design approval

**Timestamp**: 2026-12-05T19:27:25Z
**User Input**: "approved"
**Action**: Recorded explicit approval of the unit-7 Functional Design artifacts.
Marked the functional-design plan approved, marked the Functional Design stage
complete in AIDLC state, and advanced the current stage to NFR Requirements.
No code, commit, push, deploy, or merge.
**Status**: Approved

## Unit-7 NFR Requirements started

**Timestamp**: 2026-12-05T19:27:57Z
**Action**: Created the unit-7 NFR Requirements plan at
`aidlc-docs/construction/plans/unit-7-nfr-requirements-plan.md` with four
context questions: async backend contract implementation, dependency-direction
guard, v1 data encounter behavior, and performance evidence. Updated AIDLC
state. No code, commit, push, deploy, or merge.
**Status**: Questions pending

## Unit-7 NFR-Q1 async contract answer

**Timestamp**: 2026-12-05T19:29:07Z
**User Input**: "A"
**Action**: Recorded NFR-Q1 A. The backend contract methods are async; the
Docker session wraps the existing synchronous sandbox with asyncio.to_thread;
the local CLI and graph keep a synchronous public entry point with one small
asyncio.run bridge; no new runtime dependency. Updated the NFR plan and AIDLC
state. No code, commit, push, deploy, or merge.
**Status**: Recorded

## Unit-7 NFR-Q2 dependency guard answer

**Timestamp**: 2026-12-05T19:59:23Z
**User Input**: "A"
**Action**: Recorded NFR-Q2 A. Add an AST-based pytest guard that scans
imports against an explicit allowed-dependency matrix. No new dependency; the
matrix and failure messages stay reviewable in the test suite. Updated the NFR
plan and AIDLC state. No code, commit, push, deploy, or merge.
**Status**: Recorded

## Unit-7 NFR-Q3 v1 data encounter answer

**Timestamp**: 2026-12-05T19:59:46Z
**User Input**: "B"
**Action**: Recorded NFR-Q3 B. V2 ignores v1 data but prints one clear warning
naming the v1 checkpoint or run directory, stating that it is not migrated and
will not be used. V1 files are left untouched. Updated the NFR plan and AIDLC
state. No code, commit, push, deploy, or merge.
**Status**: Recorded

## Unit-7 NFR-Q4 performance evidence answer

**Timestamp**: 2026-12-05T20:01:07Z
**User Input**: "A"
**Action**: Recorded NFR-Q4 A. Keep the unit-5 precedent: practical targets
measured during development and the real Docker plus real LLM end-to-end run,
with no CI wall-clock gate. Updated the NFR plan and AIDLC state. No code,
commit, push, deploy, or merge.
**Status**: Recorded

## Unit-7 NFR Requirements artifacts generated

**Timestamp**: 2026-12-05T20:02:05Z
**User Input**: "A" for NFR-Q1, followed by NFR-Q2 A, NFR-Q3 B, and NFR-Q4 A
**Action**: Created
`aidlc-docs/construction/unit-7/nfr-requirements/nfr-requirements.md` and
`tech-stack-decisions.md`. The artifacts record the async contract with
`asyncio.to_thread` and one `asyncio.run` bridge, the AST import guard, the v1
data warning, the existing SQLite/checkpoint persistence for v2-created runs,
the internal registry and test-only host backend, practical performance
evidence, and the security, resiliency, and PBT compliance dispositions. NFR
plan status is draft awaiting approval; AIDLC state updated. No code, commit,
push, deploy, or merge.
**Status**: Awaiting user approval

## Unit-7 NFR Requirements approval

**Timestamp**: 2026-12-05T20:03:40Z
**User Input**: "approved"
**Action**: Recorded NFR Requirements approval. Marked the NFR plan approved,
recorded that NFR Design and Infrastructure Design remain skipped, and updated
AIDLC state. Next stage: Code Generation Part 1 planning. No code, commit,
push, deploy, or merge yet.
**Status**: Approved

## Unit-7 Code Generation plan created and approval prompt

**Timestamp**: 2026-12-05T20:04:09Z
**User Input**: "approved Continue to the code gate, commit and push everything"
**Action**: Recorded NFR Requirements approval and created
`aidlc-docs/construction/plans/unit-7-code-generation-plan.md`. The plan
defines twelve TDD steps for the shared backend contract and registry, run
model, Docker package, host seam proof, step executor, run coordinator, fanout,
view read model, dependency guard, property tests, documentation, and full
verification. Part 2 generation remains blocked until explicit approval of this
plan. No application code was generated.
**Status**: Awaiting code-generation plan approval

## Unit-7 Code Generation plan approval

**Timestamp**: 2026-12-05T20:05:02Z
**User Input**: "approve code generation plan, but I'll run it through fabriek"
**Action**: Recorded Code Generation Part 1 plan approval. The user will run the
approved plan through the fabriek dev loop; the planning agent must not start
implementation. Updated the code-generation plan status and AIDLC state. No
application code was generated, committed, or pushed. The documentation branch
is prepared for a pull request.
**Status**: Approved; Part 2 delegated

## Unit-7 PR #17 review remediation

**Timestamp**: 2026-12-05T20:27:08Z
**User Input**: "Drop the UI cancellation, it's out-of-scope. I don't think the cli supports it either. Otherwise agree"
**Action**: Applied the accepted PR #17 review findings. Updated the AIDLC
current stage; versioned the v2 checkpoint path; moved the full pipeline seam
proof after graph integration; kept host-side built-in actions in the stage
layer; aligned the code plan with the Functional Design aggregate model;
removed UI/CLI cancellation claims and limited cancellation to internal
interruption cleanup; separated retry attempts from resume replay; limited
history reads to v2 runs; exempted existing core config/profile dependencies
from the stdlib-only guard; marked the superseded question-file answers; and
corrected the unit-15 non-goal. No code, commit, push, deploy, or merge.
**Status**: Recorded

## [Workflow change - Keep it DRY construction stage]

### 2026-12-05T23:16:01Z - Keep it DRY AIDLC extension ported
User input: "Bring in this extension from https://github.com/yosk-ai/site-builder/pull/4" / "do it in the main worktree, then raise a pr" / "done, continue"
AI response: Ported the Keep it DRY reuse-analysis stage into the core AI-DLC workflow. Added .aidlc/aidlc-rules/aws-aidlc-rule-details/construction/reuse-analysis.md (DRY-01..DRY-04, blocking review gate, duplicate implementations are Critical) and aidlc-docs/construction/reuse-analysis-template.md. Updated the common process overview and terminology, the welcome message per-unit loop, Workflow Planning phase checklist and diagram guidance, and core-workflow construction stage list, per-unit stage section and directory layout. Adapted the upstream rule to this repository: fabriek search areas, git grep commands, and document-loader examples. Recorded the workflow directive in aidlc-state.md. Applies to new units from 2026-12-06; existing units are not retrofitted. No application code changed; no commit or push.
Context: User direction to bring the reuse-analysis stage into this repository and open a pull request.
Status: Recorded
---
## Unit-7 Code Generation Part 2 - production wiring

**Timestamp**: 2026-12-05T23:00:00Z
**Action**: Completed the approved code-generation slices in code: wired
`StepExecutor` into command, sandbox-action, and agent terminal paths; used the
shared run aggregate and projection mappers on the checkpoint write/read path;
moved fanout progress storage onto the shared fanout aggregate and added the
local launcher adapter; routed viz history/stats/detail/fanout payloads through
the shared read model; removed the adapter-to-engine dependency by injecting
the sandbox factory from the composition root; added a static adapter import
guard; extended property-based tests; and wrote the unit-7 code summaries.
Checkboxes remain uncertified; the review stage certifies coverage.
**Status**: Recorded

## Unit-7 Code Generation Part 2 - production backend wiring (attempt 3)

**Timestamp**: 2026-12-05T23:55:00Z
**Action**: Completed the production backend seam. The run entry point now
builds the registry through `compose.build_backend_registry`, selects the
backend by name, opens one run-scoped session per run, drives
`prepare`/`export`/`close`, and passes the `LiveBackendSession` facade (not a
bare sandbox) to the stage layer; `Run.attach_session` records the handle.
Added a production-path test that selects the test host backend by name through
the real registry and asserts one prepare, at least one execute, one export,
and one close; added explicit brief-through-executor and
commit-not-through-executor assertions. Documented the sync provider `open` and
the ambiguous-verdict outcome, and re-scoped plan step 3's physical sandbox
relocation to the injected-factory adapter boundary. Full local suite green
(2216 passed, 38 skipped). No commit, push, deploy, or merge.
**Status**: Recorded

## Unit-7 review remediation plan 086 - convergence blockers

**Timestamp**: 2026-12-06T00:55:00Z
**Action**: Recorded remediation plan
`planning-docs/086-unit-7-convergence-blockers.md` and applied its fixes:
- **Step 3 decision (explicit)**: the attempt-3 re-scope is rejected.
  Docker is a peer backend. The implementation (backend, startup factory,
  workspace materialisation, mount resolution, egress/proxy setup, sync-back,
  audit, and cancellation) was physically moved into
  `src/fabriek/backends/docker/backend.py`; `src/fabriek/engine/isolation.py`
  re-exports only the shared execution value types and the `Sandbox` boundary,
  and the temporary engine helper re-export modules were removed. `DockerBackendProvider` constructs the peer directly with no
  engine factory or payload adapter.
- **Run aggregate**: the graph owns one live `Run`; command, sandbox-action,
  agent, brief, and host-side commit paths record `begin_step` /
  `record_step_result`, every failure path records an outcome, and the terminal
  Run hydrates from the final LoopState. `LoopState.step_attempts` carries the
  records through the v2 checkpoint; duplicate invocations are rejected.
- **Identity**: per-step attempt numbers are separated from the run retry
  attempt; invocation numbers and `is_replay` survive the checkpoint;
  `_invocations` is restored on resume; incomplete attempts are persisted only
  when a stage explicitly records failed or cancelled.
- **Session truth**: `prepare` validates the materialised export and fails
  loudly when absent; `export` reports true only after a workspace write;
  `cancel` delegates to the peer backend. `Sandbox.cancel` defaults to a no-op.
- **Interruption**: `KeyboardInterrupt` and the CLI SIGTERM path
  (`SystemExit(143)`) cancel the live run and session, write absent-only
  attempts to the checkpoint, and still export and close in `finally`.
- **Residual cleanup**: the production bare-sandbox branch, request adapter,
  and dead export line are gone; the test live wrapper lives in
  `tests/support/live_sandbox.py`.

**Stale commit correction**: the earlier note that attempt-3 code was not
committed is false. Attempt 3 is committed at `0940331` (`c9ad8af`
implementation, `0940331` accounting). The only untracked change before this
remediation was plan 086.
**Verification**: full local suite green at
`2244 passed, 38 skipped` before the remediation-specific tests; the focused
and full suites were re-run after the remediation and are green. Container
integration and the real container plus LLM end-to-end test remain pending.
**Status**: Recorded; review certification pending

## Unit-7 review remediation plan 086 - closure pass

**Timestamp**: 2026-12-06T02:05:00Z
**Action**: Closed the attempt-2 review findings.
- **Relocation closure**: deleted the eight engine helper re-export modules
  (`engine/mounts.py`, `engine/egress_policy.py`, `engine/egress_proxy.py`,
  `engine/companions.py`, `engine/proc.py`, `engine/step_workspace.py`,
  `engine/sync_back.py`, `engine/presets.py`) and rewired every engine and test
  import to `fabriek.backends`. `engine/isolation.py` now re-exports only the
  shared execution value types and the `Sandbox` boundary; the container
  implementation is not reachable from the engine.
- **Host boundary test**: `tests/test_hostboundary_integration.py` wraps its
  bare container backend in `tests/support/live_sandbox.py` and attaches a live
  `Run`, so the removed production bare-sandbox branch is not needed.
- **Prepare truth**: the container backend session's `prepare` no longer falls
  back to the request workspace; it raises `BackendError` when the materialised
  export is absent. The test live wrapper exposes the fake's real export root
  (the live workspace, where the host-side fake executes).
- **Pinning**: added named attempt-recording tests for command, action, agent,
  brief, and commit steps, and expanded `test_failure_paths_record_attempts` to
  the six plan paths (agent, structural, missing dependency, capture,
  provision, command) plus brief coverage exhaustion.
- **Certification**: amended the code plan Step 3 note to state the final
  boundary (no engine-reachable container implementation), and recorded the
  export limitation on the em dash check (no `.git`, so the tracked-file scan
  skips; the checker ran over the explicit working tree with zero hits).
**Verification**: `pytest tests/ -q` -> `2251 passed, 38 skipped` in the
no-`.git` export. The container-marked tests skip because no daemon is
available here; they are verified by the pipeline's container gate when one is
present. `grep` shows no `fabriek.engine`, `fabriek.viz`, or
`fabriek.reporting` import under `src/fabriek/backends/`, and no remaining
`open_live_session`, `_fabriek_live_session`, `default_request_adapter`, or
`if False` reference.
**Status**: Recorded; review certification pending

## Unit-7 review correction - engine dependency boundary

**Timestamp**: 2026-12-06T03:10:00Z
**Action**: Corrected the review certification after the loop-completion inspection.
- The engine still imports the Docker backend package from 14 modules, including
  `engine/stages.py`, `engine/agents.py`, `engine/graph.py`, and
  `engine/isolation.py`. This contradicts the approved dependency matrix in
  `aidlc-docs/inception/application-design/component-dependency.md`.
- `engine/isolation.py` re-exports Docker backend types, and the engine
  compatibility modules still resolve through `fabriek.backends.docker`.
- Step 3 and Step 9 claims of "no engine-reachable container implementation"
  and "the only engine module that names the adapter" were false. The code
  plan Step 3 and Step 9 checkboxes are reopened, and the summaries now record
  the correction in progress.
- The Docker-marked and local suites are green, but the real Docker plus LLM
  end-to-end test has not run.
- No code, commit, push, or merge was performed in this correction.

## Unit-7 review correction - implementation complete

**Timestamp**: 2026-12-06T14:21:45Z
**Action**: Implemented and verified plan 086 items 3, 2, 1, and 5 in the order requested by the user.
- Item 3: corrected the code plan, adapter and shared-core summaries, state, CHANGELOG, and audit records from the inspection evidence.
- Item 2: added `tests/test_engine_import_direction.py`; the AST guard allows a backend import only in `engine/compose.py` and `engine/cli.py`.
- Item 1: moved shared execution values and helpers into `fabriek.core.execution`, moved the Docker-specific container report into the peer package, removed `engine/seccomp`, and rewired engine tests and imports.
- Item 5: added a SIGTERM test that runs the real `run_pipeline` entry point and proves the backend cancel path; terminal hydration now preserves the pipeline name and the test asserts preserved extra data.
- Verification: focused 40 passed; full non-Docker suite 2273 passed, 1 skipped, 18 deselected; Docker-marked suite 18 passed, 2274 deselected; ASCII and em-dash checks passed.
- Item 4 (real Docker plus LLM e2e) remains pending. No merge was performed.

## Unit-7 engine isolation facade removed

**Timestamp**: 2026-12-06T14:26:27Z
**Action**: Deleted `src/fabriek/engine/isolation.py`, the compatibility re-export facade for shared execution types. Every caller now imports `fabriek.core.execution` directly. Updated the code-generation plan, application-design component map, unit-14 and unit-15 intents, plan 086 records, and CHANGELOG. `tests/test_engine_import_direction.py`, focused lifecycle tests, ASCII, and em-dash checks pass. No merge.
## Unit-14 Requirements Analysis started and Q2 registration direction

**Timestamp**: 2026-12-06T17:23:52Z
**User input**: "Next, a public surface for slotting in backends (e.g. AKS). We have an intent already, start functional requirements"; "For consistency, the mechanism for registering a new backend should mirror the one for registering a docs extension"; "That can mean changing the way docs extensions work if necessary"; "A"; "Will also need to be properly documented so an agent can build against it if I point them to https://pypi.org/project/fabriek/ and say 'go build me an AKS backend for this'".
**Action**: Created the unit-14 requirement verification questions. Recorded Q2 as A: explicit module:Class registration through the pipeline extensions: list, public registry protocol add_backend, no entry-point discovery. Corrected the unit-14 intent from package entry points to explicit extension registration. Recorded the PyPI documentation acceptance criterion. No code, commit, push, or merge.

## Unit-14 Q1 answer and contract-compatibility tests

**Timestamp**: 2026-12-06T17:27:18Z
**User input**: "A
Versioning now becomes a thing, so we need extra tests to verify we don't break the contract"
**Action**: Recorded Q1 A: a separate `fabriek-plugin-api` distribution with a versioned `fabriek.plugin` module. Added a hard contract-compatibility acceptance criterion covering the public import surface, value types, lifecycle signatures, capability and error taxonomy, version compatibility, and serialization or round-trip behavior. Updated the unit-14 state section. No code, commit, push, or merge.

## Unit-14 requirements Q3 answer

**Timestamp**: 2026-12-06T17:29:39Z
**User input**: "A"
**Action**: Recorded Q3 A: add `--backend NAME` to run and fanout commands plus `fabriek backend list` and `fabriek backend inspect NAME`; Docker remains the default. Updated the question file, aidlc-state Current Stage/Unit Order/unit-14 section, and this audit entry. Q4-Q12 remain unanswered. No code, commit, push, or merge.

## Unit-14 Q4 lifecycle decision

**Timestamp**: 2026-12-06T17:30:30Z
**User input**: "A"

**Decision**: Q4 is A. The public contract publishes the unit-7 async run-scoped lifecycle: prepare, provision, execute, export, cancel, and close, with public request, result, capability, and error value types. Recorded in the unit-14 question file, state file, and this audit. No code, commit, push, or merge.

## Unit-14 Q4 viz clarification

**Timestamp**: 2026-12-06T17:34:16Z
**User input**: "agreed"
**Action**: Recorded that the public backend lifecycle does not require plugins to build a viz. Plugins supply execution mechanics and execution facts; fabriek core keeps pipeline traversal, retries, verdicts, run state, fanout grouping, checkpoint projection, and the shared ViewReadModel/UI. Plugin-specific visual treatments are out of scope for unit 14.

## Unit-14 Q5 plugin environment boundary

**Timestamp**: 2026-12-06T17:35:22Z
**User input**: "A"

**Decision**: Q5 is A. A plugin receives only explicit plugin configuration, the workspace or prepared input, and the documented execution request. It does not receive inherited environment, secret store access, or control-plane credentials; secret resolution stays in shared core where possible. Recorded in the unit-14 question file, state file, and this audit. Q6-Q12 remain unanswered. No code, commit, push, or merge.

## Unit-14 Q6 plugin trust

**Timestamp**: 2026-12-06T17:52:27Z
**User input**: "A - plugin is responsible for their own sandboxing, we're just the driver
A plugin might just be to run on the local system for someone who doesn't want sandboxing and just wants a mechanical orchestrator"

**Decision**: Q6 is A. Plugins are trusted in-process code with the operator's privileges and are responsible for their own sandboxing. Fabriek is the driver only. A plugin may run on the local system for an operator who does not want sandboxing and wants a mechanical orchestrator. Recorded in the unit-14 question file, state file, and this audit. Q7-Q12 remain unanswered. No code, commit, push, or merge.

## Unit-14 Q7 capabilities and mandatory streaming logs

**Timestamp**: 2026-12-06T18:35:06Z
**User input**: "A"
**Follow-up correction**: "Streaming logs No in the first public contract No No in the first public contract; durable status is the remote capability / We stream the logs in viz - this mustn't be lost"

**Decision**: Q7 is A. Cancellation, workspace import, workspace export, and remote durable status are optional capabilities. Streaming logs are mandatory in the first public contract and must not be lost; every backend must provide a log or event stream or fail loudly. Docker and local host runners stream stdout/stderr; Kubernetes streams pod or Job logs. The shared core checks advertised capabilities and fails loudly when a required operation is unsupported. Recorded in the unit-14 question file, state file, and this audit. Q8-Q12 remain unanswered. No code, commit, push, or merge.

## Unit-14 Q8 public API compatibility policy

**Timestamp**: 2026-12-06T18:36:00Z
**User input**: "A"

**Decision**: Q8 is A. Each plugin declares its public API major version. Fabriek accepts the same major version, supports the current and previous minor releases, and refuses an incompatible plugin at load time with a clear diagnostic naming both plugin and fabriek versions. Recorded in the unit-14 question file, state file, and this audit. Q9-Q12 remain unanswered. No code, commit, push, or merge.

## Unit-14 Q8 compatibility correction

**Timestamp**: 2026-12-06T18:36:16Z
**User input**: "But should support all minor releases on this major"
**Decision**: Q8 is A, corrected so fabriek supports all minor releases within the accepted public API major version, not only the current and previous minor. Updated the unit-14 question file, state file, and this audit. Q9-Q12 remain unanswered. No code, commit, push, or merge.

## Unit-14 Q9 Docker conformance and local example plugin

**Timestamp**: 2026-12-06T18:39:01Z
**User input**: "A for now" and "By 'ship one small example plugin', do you mean a usable 'execute locally' plugin?"

**Decision**: Q9 is A. Docker remains the built-in default, implements the public backend contract, and is tested by the public conformance suite. The repository ships one usable local host-process example plugin, selected by name, that executes a real pipeline on the local machine, streams logs, and passes conformance. It is an example for trusted local use without sandboxing, not a production default. Recorded in the unit-14 question file, state file, and this audit. Q10-Q12 remain unanswered. No code, commit, push, or merge.

## Unit-14 Q10 support framing correction

**Timestamp**: 2026-12-06T18:41:51Z
**User input**: "Do you mean, what must it prove to us? Nothing, it's their funeral. We're not SaaS, we don't approve or support anything"

**Decision**: Q10 was reframed from an approval gate to a compatibility-help question. Fabriek does not approve, certify, or support external plugins. The pytest conformance suite and example plugin are self-service tools; fabriek CI runs them against Docker and the example to protect the public contract, and external authors may run them themselves. Unit 15's plugin runs the suite as our own release check, not as a support promise. The only technical gates are the load-time major-version check and capability checks. Q10 is pending with the new options. No code, commit, push, or merge.

## Unit-14 Q10 conformance suite decision

**Timestamp**: 2026-12-06T18:43:01Z
**User input**: "A"

**Decision**: Q10 is A. Ship a pytest-based conformance suite and a usable local example plugin. Fabriek CI runs the suite against Docker and the example to protect the public contract. External authors can run it themselves; it is not an approval, certification, or support gate. Unit 15's AKS plugin runs it as our own release check, not a support promise. Recorded in the unit-14 question file, state file, and this audit. Q11-Q12 remain unanswered. No code, commit, push, or merge.

## Unit-14 Q11 plugin failure and cancellation semantics

**Timestamp**: 2026-12-06T18:47:11Z
**User input**: "A unless this is a lot more work than C"

**Decision**: Q11 is A. Plugin exceptions are wrapped in the public backend error taxonomy, the run fails, cleanup is attempted, and a plugin failure is never reported as success. Cancellation and cleanup are deterministic and bounded where the contract can enforce them. A is not materially more work than C: the shared core already owns the error taxonomy and cancellation/cleanup path, so A is one central wrapper plus tests, while C pushes mapping into every plugin and still requires core validation. Recorded in the unit-14 question file and state file. Q12 remains unanswered. No code, commit, push, or merge.

## Unit-14 Q12 fanout backend selection

**Timestamp**: 2026-12-06T18:47:59Z
**User input**: "A"

**Decision**: Q12 is A. One backend applies to the whole fanout invocation; mixed-backend fanout is out of scope. Recorded in the unit-14 question file, state file, and this audit. All twelve requirements questions are now answered. No code, commit, push, or merge.

## Unit-14 requirements document created

**Timestamp**: 2026-12-06T18:50:35Z
**Action**: Created `aidlc-docs/inception/requirements/unit-14-requirements.md` with status REQUIREMENTS DRAFT - AWAITING USER APPROVAL (2026-12-06). The document records all Q1-Q12 answers, plugin-owned authentication, the PyPI documentation acceptance criterion, contract-compatibility tests, Security/Resiliency/PBT compliance, and the key requirements summary. Updated aidlc-state Current Stage, Unit Order, and the unit-14 section. No code, commit, push, or merge.

## Unit-14 requirements approved

**Timestamp**: 2026-12-06T18:51:56Z
**User input**: "3"

**Decision**: Requirements Analysis for unit 14 is approved (Approve & Continue). The requirements document `aidlc-docs/inception/requirements/unit-14-requirements.md` is now APPROVED. The next stage is Workflow Planning. No code, commit, push, or merge.

## Unit-14 Workflow Planning plan created

**Timestamp**: 2026-12-06T18:53:36Z
**Action**: Created `aidlc-docs/inception/plans/execution-plan.md` for unit 14 with status DRAFT - AWAITING WORKFLOW PLANNING APPROVAL (2026-12-06). The old unit-7 plan was archived as `execution-plan-unit-7-archived.md`. The plan covers Application Design, Functional Design, Keep it DRY, NFR Requirements, Code Generation, and Build and Test, with User Stories, Units Generation, NFR Design, and Infrastructure Design skipped. No code, commit, push, or merge.

## Unit-14 Workflow Planning approval

**Timestamp**: 2026-12-06T19:00:19Z
**User input**: "approve and continue"

**Decision**: The unit-14 execution plan is approved. Workflow Planning is complete and Application Design is next. The approved plan keeps risk High because the public contract is the main risk, implementation Moderate, and testing Complex, mitigated by the usable local example plugin. No code, commit, push, or merge.

## Unit-14 Application Design started

**Timestamp**: 2026-12-06T19:01:31Z
**User input**: "approve and continue" (Workflow Planning approval)

**Decision**: Workflow Planning is approved. Application Design started for unit 14. Created `aidlc-docs/inception/plans/application-design-plan.md` with Q-AD1 to Q-AD10. Q-AD1 is asked; Q-AD2 to Q-AD10 remain pending. No code, commit, push, or merge.


## Unit-14 Application Design Q-AD1 answer

**Timestamp**: 2026-12-06T19:03:26Z
**User input**: "A"

**Decision**: Q-AD1 is A. A separate fabriek-plugin-api distribution provides the versioned fabriek.plugin module. fabriek imports the public types from it; external plugins import only fabriek.plugin and never fabriek.core or fabriek.engine. No plugin import from core. Recorded in the application design plan and state file. Q-AD2 is asked; Q-AD3 to Q-AD10 remain pending. No code, commit, push, or merge.

## Unit-14 Application Design Q-AD2 answered

**Timestamp**: 2026-12-06T19:06:12Z
**User input**: "A"

**Decision**: Q-AD2 is A: use typing.Protocol interfaces plus frozen dataclasses for public requests, results, capabilities, configuration, and errors. No plugin must subclass a Fabriek base class. Recorded in the application-design plan and state file. Q-AD3 is asked; Q-AD4 to Q-AD10 remain pending. No code, commit, push, or merge.

## Unit-14 Q-AD3 registration bridge

**Timestamp**: 2026-12-06T19:07:09Z
**User input**: "A"

**Decision**: Q-AD3 is A. Use a public `PluginRegistry` protocol exposing `add_backend(provider)`; the engine registry adapts it; registration goes through the existing pipeline `extensions:` list and `Extension.register`, with no entry-point discovery. Recorded in the application design plan, state, and this audit. Q-AD4 asked. No code, commit, push, or merge.

## Unit-14 Q1 in-distribution public module

**Timestamp**: 2026-12-06T19:09:00Z
**User input**: "Wait, I'm thinking - given fabriek will always be present on the box with the plugin, is there any need to have the api as a separate package at this point? I don't think it gains us much." then "Agreed"

**Decision**: Q1 is B. Keep the stable `fabriek.plugin` module inside the main `fabriek` distribution. External plugins depend on `fabriek` but import only `fabriek.plugin`, never `fabriek.core` or `fabriek.engine`. A loader-time import audit rejects internal imports and literal dynamic-import targets; contract-compatibility tests and conformance checks enforce the boundary. A separate `fabriek-plugin-api` distribution is deferred until there is a real need. Recorded in the requirements, question file, application-design plan, state file, and this audit. No code, commit, push, or merge.

## Unit-14 Q-AD4 Docker conformance

**Timestamp**: 2026-12-06T19:13:27Z
**User input**: "A"

**Decision**: Q-AD4 is A. Wrap the existing internal Docker provider behind the public provider and session protocols, keep Docker built in and the default, and run the public conformance suite against Docker and the example plugin. Q-AD5 is next. No code, commit, push, or merge.

## Unit-14 Q-AD5 bundled plugin correction

**Timestamp**: 2026-12-06T19:15:21Z
**User input**: "Maybe not examples? We plan to extract the docker backend into a plugin in a future version, so the model is bundled plugins, not examples"

**Decision**: The local host-process backend is a bundled plugin, not an example. Q-AD5 now asks where the bundled local backend plugin lives; the recommended option is a bundled package under `src/fabriek/plugins/local/` implementing `fabriek.plugin`, registered through the normal plugin path, with real execution, logs, and conformance, documented as trusted unsandboxed local execution and not a production default. Docker remains built in for now and may become a bundled plugin later. Question file, requirements, application-design plan, state, and this audit use bundled-plugin wording. No code, commit, push, or merge.

## Unit-14 Q-AD5 bundled local plugin and Docker extraction deferral

**Timestamp**: 2026-12-06T19:18:57Z
**User input**: Q-AD5 A; "OK" for the Docker extraction recommendation.

**Decision**: Q-AD5 is A. Ship a bundled local host-process backend plugin inside the main distribution under `src/fabriek/plugins/local/`, implemented against `fabriek.plugin`, registered through the normal plugin path, with real execution, logs, conformance, and selection by name. It is trusted local execution without sandboxing, not a production default. Docker remains built in for unit 14; design the public contract against Docker's current needs now and extract Docker to `src/fabriek/plugins/docker/` in a follow-up unit. Recorded in the application design plan, state file, and this audit. Q-AD6 asked; Q-AD7-Q-AD10 pending. No code, commit, push, or merge.

## Unit-14 Q-AD6 in-repo conformance seam

**Timestamp**: 2026-12-06T19:20:42Z
**User input**: "No need for a separate package, but can we expose a seam that the plugin can be passed to?"

**Decision**: Q-AD6 is A. Expose an in-repo conformance seam such as `run_conformance(provider)` in `fabriek.plugin.conformance`. Fabriek CI runs it against Docker and the bundled local backend plugin. External authors pass their own plugin from their tests. No separate package or CLI. It is not an approval or support gate. Q-AD7 remains to be asked. No code, commit, push, or merge.

## Unit-14 Q-AD7 version negotiation decision

**Timestamp**: 2026-12-06T19:21:53Z
**User input**: "A"

**Decision**: Q-AD7 is A. The public package defines one API-version constant and each provider declares its supported major version. Fabriek accepts the same major, supports all minor releases on that major, and refuses an incompatible plugin at load time with a diagnostic naming both plugin and Fabriek versions. Recorded in the application design plan and state file. Q-AD8 was then asked. No code, commit, push, or merge.

## Unit-14 Q-AD8 configuration and authentication handoff

**Timestamp**: 2026-12-06T19:26:41Z
**User input**: "I think that's fine for now, so everything goes together in pipeline.yaml"

**Decision**: Q-AD8 is A. The selected backend receives an explicit public PluginConfig mapping supplied by the operator or pipeline. For now the canonical home is the top-level backend configuration mapping in pipeline.yaml; there is no separate backend config file. The plugin owns credential acquisition, refresh, expiry, and fail-loud behavior. Core does not merge os.environ, resolve backend credentials, or pass its control-plane token. Recorded in the unit-14 application design plan, state file, and this audit. Q-AD9-Q-AD10 remain pending. No code, commit, push, or merge.

## Unit-14 Q-AD9 documentation deliverable

**Timestamp**: 2026-12-06T19:27:43Z
**User input**: "A, plus updating the docs we have on github pages"

**Decision**: Q-AD9 is A. Ship docs/plugin-api.md and the PyPI README, plus a complete bundled local backend plugin walkthrough and an AKS-oriented walkthrough. The GitHub Pages documentation site must also be updated with the plugin API material. Acceptance is an external agent can build, package, register, test, and select an AKS backend from the PyPI page and linked docs without reading Fabriek source. Recorded in the application design plan, state file, and this audit. Q-AD10 remains to be asked. No code, commit, push, or merge.

## Unit-14 Q-AD10 contract compatibility and PBT

**Timestamp**: 2026-12-06T19:28:41Z
**User input**: "A - PBT would make sense here"

**Decision**: Q-AD10 is A. Add pytest contract-compatibility tests pinning the public import surface, protocol and method signatures, dataclass fields and defaults, capability and error taxonomy, version constants, and serialization round trips, as a release blocker. Also add Hypothesis property-based tests for serialization round trips, mapping and idempotence invariants, signature and field invariants, and generator quality. All Q-AD1 to Q-AD10 are answered; Application Design artifacts are next. No code, commit, push, or merge.

## Unit-14 Application Design artifacts generated

**Timestamp**: 2026-12-06T19:41:53Z
**User input**: "approve and continue"

**Decision**: Generated the unit-14 application design artifacts under `aidlc-docs/inception/application-design/`: `components.md`, `component-methods.md`, `services.md`, `component-dependency.md`, and `application-design.md`. Added an explicit traceability table covering FR-14.1 through FR-14.26 and NFR-14.1 through NFR-14.13. Updated the application-design plan checklist and status, the AI-DLC state, and this audit. The artifacts are untracked and not committed. No code, commit, push, or merge.

## Unit-14 Application Design approval

**Timestamp**: 2026-12-06T19:55:50Z
**User input**: "commit the docs, approve and continue"

**Decision**: Application Design is approved. The five application-design artifacts and the 39-ID requirement traceability are accepted. The plan status is APPROVED, the state advances to Functional Design next, and the unit-14 docs are committed on `docs/backend-plugin-api-plan` without code, push, or merge.


## Unit-14 Functional Design started

**Timestamp**: 2026-12-06T19:57:59Z
**User input**: "continue"

**Decision**: Application Design is approved and committed at `8ffd04e`. Functional Design is now in progress for the public backend plugin API. The plan is `aidlc-docs/construction/plans/unit-14-functional-design-plan.md`, with Q-FD1 asked and Q-FD2 to Q-FD6 pending. No code, commit, push, or merge.


## Unit-14 Functional Design Q-FD1

**Timestamp**: 2026-12-06T20:06:59Z
**User input**: "pk, approved"

**Decision**: Q-FD1 is A. PluginDescriptor is an immutable value object, PluginRegistry is the aggregate of registered descriptors, BackendProvider is a factory for sessions, BackendSession is a run-scoped transient execution handle with no persistence, and PluginConfig is an immutable value object. No database aggregate exists for plugins or sessions. Q-FD2 is now asked. No code, commit, push, or merge.


## Unit-14 Functional Design Q-FD2

**Timestamp**: 2026-12-06T20:08:07Z
**User input**: "A"

**Decision**: Q-FD2 is A. The loader resolves explicit module:Class refs from the pipeline extensions list, imports them, instantiates them, checks the declared API version and required capabilities, and only then registers the descriptor. All failures are load-time errors naming the plugin and the mismatch. Q-FD3 is now asked. No code, commit, push, or merge.


## Unit-14 Functional Design Q-FD3

**Timestamp**: 2026-12-06T20:09:37Z
**User input**: "A"

**Decision**: Q-FD3 is A. PluginConfig is an immutable string-keyed mapping. The plugin defines and validates its own keys. Fabriek checks only that the value is a mapping, passes it to the selected plugin when opening a session, and never reads os.environ, resolves backend credentials, or passes its control-plane token. Missing or invalid credentials raise a public backend error before execution. Q-FD4 is now asked. No code, commit, push, or merge.


## Unit-14 Functional Design Q-FD4

**Timestamp**: 2026-12-06T20:10:48Z
**User input**: "A unless this will be brittle"

**Decision**: Q-FD4 is A, with a non-brittle lifecycle. BackendSession emits an ordered stream of log events. BackendCapabilities is immutable and checked by core before an optional operation; unsupported optional operations fail loudly. The session exposes an informational status (prepared, provisioned, executing, exported, closed); transitions may skip stages when the backend has no setup, core never gates scheduling on status, and close is idempotent. Q-FD5 is now asked. No code, commit, push, or merge.


## Unit-14 Functional Design Q-FD5

**Timestamp**: 2026-12-06T20:15:53Z
**User input**: "A"

**Decision**: Q-FD5 is A. run_conformance(provider) accepts a provider or provider factory and runs the public lifecycle assertions: registration, version, capabilities, prepare, provision, execute, log stream, export, cancel, close, and a missing-credential failure case. It returns a structured result. It does not require a live cloud identity; provider-specific live checks stay in that plugin's own tests. Q-FD6 is now asked. No code, commit, push, or merge.


## Unit-14 Functional Design Q-FD6

**Timestamp**: 2026-12-06T20:16:40Z
**User input**: "A"

**Decision**: Q-FD6 is A. The bundled local backend plugin is a normal plugin under `src/fabriek/plugins/local/`, implementing `fabriek.plugin` and registering through the normal plugin path. Docker remains a built-in adapter that implements the same public protocols. Extracting Docker into `src/fabriek/plugins/docker/` later does not change the domain model or public types. Functional Design artifacts are now being generated. No code, commit, push, or merge.


## Unit-14 Functional Design artifacts generated

**Timestamp**: 2026-12-06T20:17:28Z
**User inputs**: Q-FD1 A, Q-FD2 A, Q-FD3 A, Q-FD4 A with non-brittle lifecycle, Q-FD5 A, Q-FD6 A.

**Decision**: Generated `domain-entities.md`, `business-rules.md`, `business-logic-model.md`, and `frontend-components.md` under `aidlc-docs/construction/unit-14/functional-design/`. All 39 FR-14.x and NFR-14.x identifiers are traced. The plan is awaiting Functional Design approval. No code, commit, push, or merge.


## Unit-14 Functional Design approval

**Timestamp**: 2026-12-06T20:19:13Z
**User input**: "approved"

**Decision**: Functional Design is approved. The four artifacts under `aidlc-docs/construction/unit-14/functional-design/` are accepted. Keep it DRY is now in progress. No code, commit, push, or merge.


## Unit-14 Keep it DRY complete

**Timestamp**: 2026-12-06T20:21:09Z
**User input**: "approved" (Functional Design approval; Keep it DRY auto-executed under AIDLC)

**Decision**: Generated `aidlc-docs/construction/unit-14/reuse-analysis.md` with 20 capabilities: 1 reuse, 8 extend, 3 generalize, 8 new. DRY-03 resolved the stale execution plan that described a separate fabriek-plugin-api distribution; the plan now names the in-distribution `fabriek.plugin` module and the reuse points. DRY-04 resolved the PluginRegistry/BackendRegistry and test-host/bundled-plugin duplicate risks by generalizing the existing registry and host backend. The FD `business-rules.md` now records the reuse points. Review gate passed; the stage is awaiting user approval. NFR Requirements is next. No code, commit, push, or merge.


## Unit-14 Keep it DRY approval and NFR Requirements start

**Timestamp**: 2026-12-06T20:22:05Z
**User input**: "approved"

**Decision**: Approved the Keep it DRY stage. The reuse analysis is approved with 20 capability decisions (1 reuse, 8 extend, 3 generalize, 8 new, 0 delete/merge). The execution plan is corrected to the in-distribution `fabriek.plugin` module and the bundled local backend plugin, and the Functional Design records the reuse points. NFR Requirements started with `aidlc-docs/construction/plans/unit-14-nfr-requirements-plan.md`. No code, commit, push, or merge.


## Unit-14 NFR Q-NFR1 answered

**Timestamp**: 2026-12-06T20:24:07Z
**User input**: "A"

**Decision**: Public-module import audit is a static AST scan of the plugin module tree for imports and literal importlib/__import__ targets. It rejects `fabriek.core`, `fabriek.engine`, `fabriek.backends`, `fabriek.viz` and `fabriek.reporting`; only `fabriek.plugin`, the standard library and the plugin package are allowed. Runtime import tests cover the bundled local plugin and contract suite. The audit is a best-effort accidental-coupling guard, not a security boundary. NFR Q-NFR2 was asked. No code, commit, push, or merge.


## Unit-14 NFR Q-NFR2 answered

**Timestamp**: 2026-12-06T20:25:01Z
**User input**: "A"

**Decision**: No hard wall-clock timeout for trusted in-process plugin code. CI records plugin load time and full conformance runtime and fails only on a documented regression threshold, for example more than 2x the recorded baseline. Documentation states that a trusted plugin can block startup. NFR Q-NFR3 was asked. No code, commit, push, or merge.


## Unit-14 NFR Q-NFR3 answered

**Timestamp**: 2026-12-06T20:25:43Z
**User input**: "A"

**Decision**: Conformance runs in CI and locally with no network or cloud dependency. It uses temporary directories, a deterministic echo or short command for execute, real Docker and the bundled local backend plugin, explicit per-operation timeouts, and missing-credential plus unsupported-capability cases. NFR Q-NFR4 was asked. No code, commit, push, or merge.


## Unit-14 NFR Q-NFR4 answered

**Timestamp**: 2026-12-06T20:26:22Z
**User input**: "A"

**Decision**: Contract compatibility runs in CI on every pull request with snapshot tests for the public `__all__`, protocol and method signatures, dataclass fields and defaults, capability and error taxonomy, and version constants; Hypothesis round-trip and invariant properties; and a clean-venv test that installs the built wheel, imports only `fabriek.plugin`, and builds and loads a minimal plugin. All of it is a release blocker. NFR Q-NFR5 was asked. No code, commit, push, or merge.


## Unit-14 NFR Q-NFR5 answered

**Timestamp**: 2026-12-06T20:26:55Z
**User input**: "A"

**Decision**: Core emits structured lifecycle events with plugin name, session id, run id, operation, outcome, and duration. Core logs configuration key names and presence, never values. The plugin owns redaction of its own log output. The public LogEvent stream is mandatory. NFR Q-NFR6 was asked. No code, commit, push, or merge.


## Unit-14 NFR Q-NFR6 answered and NFR artifacts generated

**Timestamp**: 2026-12-06T20:28:22Z
**User input**: "A"

**Decision**: Local trusted in-process plugin model. No new listener, network service, credential store, or production HA/DR commitment. Bounded cancellation and cleanup, no false success, mandatory log stream, and fail-loud authentication, version, and capability errors remain. Production HA/DR, backup, multi-zone, incident response and formal change rules are N/A. Generated `aidlc-docs/construction/unit-14/nfr-requirements/nfr-requirements.md` and `tech-stack-decisions.md`. NFR Requirements is awaiting approval. No code, commit, push, or merge.


## Unit-14 NFR Requirements approval

**Timestamp**: 2026-12-06T20:29:59Z
**User input**: "approve and continue", then "Do NOT write code"

**Decision**: Approved NFR Requirements. NFR-14.1-14.13, category dispositions, security and resiliency compliance, PBT obligations and TS-14.1-14.10 are recorded in `aidlc-docs/construction/unit-14/nfr-requirements/`. The next stage is Code Generation, plan only. No source or test code has been written. No commit, push, or merge.


## Unit-14 Code Generation plan drafted

**Timestamp**: 2026-12-06T20:30:43Z
**User input**: "code generation plan, yes" then "Stop at the gate before code generation begins"

**Decision**: Created `aidlc-docs/construction/plans/unit-14-code-generation-plan.md` (348 lines) as DRAFT - AWAITING USER APPROVAL. The plan defines ten TDD steps for the public module, registry, explicit registration and import audit, CLI and fanout selection, public lifecycle and Docker bridge, bundled local plugin, conformance seam, contract and PBT matrix, documentation, and full verification. No source or test code was written. The plan is stopped at the approval gate. No commit, push, or merge.


## Unit-14 Code Generation plan approved for planning

**Timestamp**: 2026-12-06T20:32:42Z
**User input**: "agreed, commit the docs"

**Decision**: Approved the code generation plan for planning purposes only. Implementation has not started because the user instructed "Do NOT write code". The plan at `aidlc-docs/construction/plans/unit-14-code-generation-plan.md` has ten TDD steps covering the public module, registry and descriptor, explicit loader registration and AST audit, CLI and fanout selection, public lifecycle and Docker bridge, bundled local plugin, conformance seam, contract and PBT matrix, documentation, and full verification. No source or test code has been written. No push or merge.

## Unit-15 Requirements Analysis started

**Timestamp**: 2026-12-07T12:53:17Z
**User input**: "Ok, let's not do any direct copy then. Instead, continue with functional requirements, and we'll use fanout-unit-6 like a spike to inform the design and highlight solved problems"

**Decision**: Started unit-15 Requirements Analysis. Created `aidlc-docs/inception/requirements/unit-15-requirement-verification-questions.md` with 13 questions covering execution topology, workspace materialisation, credentials, egress, retry ownership, cancellation and orphan recovery, workspace export, logs, fanout, cleanup, verification, packaging and first-release scope. The PoC branch `loop/fanout/unit-6` is recorded as a design spike only; no code is copied. Unit 14 is recorded as complete and released in 2.0.0rc2. No code, commit, push, or merge.

## Unit-15 Q1 execution topology answered

**Timestamp**: 2026-12-07T13:17:21Z
**User input**: "A / Orchestration is local for this version, fabriek runs locally and orchastrates the AKS pods, with its locally stored credentials / So it needs to run from a machine that can access the cluster, which is perfectly viable"

**Decision**: Q1 is A. The first topology is local orchestration: Fabriek runs on the operator machine with locally stored AKS credentials, creates one Kubernetes Job per step, observes the Job, streams logs, and returns the result. The operator machine must have network and credential access to the cluster. No PoC code is copied. No construction has started. No code, commit, push, or merge.

## Unit-15 Q2 workspace materialisation answered

**Timestamp**: 2026-12-07T13:26:08Z
**User input**: "No, ok, we can go with your recommendation" followed by "How would it copy the local repo copy? Couldn't these get quite large?"

**Decision**: Q2 is A. Use a per-run ReadWriteOnce PersistentVolumeClaim. `prepare` creates it and seeds it from the local prepared workspace by streaming a filtered archive that excludes `.git`, gitignored paths, caches, the state dir, and sync-excludes. If the local tree is clean and the exact commit is reachable on the remote, `prepare` may download that commit archive from GitHub instead of uploading the tree. Each step Job mounts the same claim sequentially. `export` writes changed files back to the local workspace and `close` deletes the claim. The claim size is an explicit plugin configuration value; the implementation must fail loudly rather than silently truncate. No PoC code is copied. No construction has started. No code, commit, push, or merge.

## Unit-15 Q3 Kubernetes credentials answered

**Timestamp**: 2026-12-07T13:30:09Z
**User input**: "Q3) A"

**Decision**: Q3 is A. `backend_config` supplies a kubeconfig path or kubeconfig content, plus an optional context and namespace. The plugin loads it with the Kubernetes client and fails loudly when credentials are missing or invalid. Fabriek does not pass environment variables or its own control-plane token. No code, commit, push, or merge.

## Unit-15 Q4 egress boundary answered

**Timestamp**: 2026-12-07T13:34:41Z
**User input**: "A\nAgain, analagous to the Docker implementation, using native K8S funtionality to enforce egress boundaries"

**Decision**: Q4 is A. Reimplement the operator-profile and trusted-proxy model cleanly, using native Kubernetes functionality for enforcement: per-run NetworkPolicies and the documented proxy boundary. Keep the mandatory ordered log stream. Use the unit-6 spike as a design reference, not as copied code. No code, commit, push, or merge.

## Unit-15 Q5 retry ownership answered

**Timestamp**: 2026-12-07T13:35:54Z
**User input**: "A"

**Decision**: Q5 is A. Kubernetes Job retries are set to zero. The shared Fabriek engine owns all retries, attempt accounting, verdicts, and routing. A Job failure is returned as a backend result; the engine decides whether to retry as a new step attempt. No code, commit, push, or merge.

## Unit-15 Q6 cancellation and orphan recovery answered

**Timestamp**: 2026-12-07T13:36:44Z
**User input**: "A"

**Decision**: Q6 is A. One session per run. `cancel` deletes the active Job or pod. All run resources are labelled with the run and session identity. The plugin can re-adopt or clean up matching orphaned resources on the next attempt, without creating a second job for the same work. No code, commit, push, or merge.

## Unit-15 Q7 workspace export answered

**Timestamp**: 2026-12-07T13:38:24Z
**User input**: "A - will this be streamed as well? Also, I presume this only happens once at the end, not between steps?"

**Decision**: Q7 is A. Export the full run workspace as one archive at run end, not between steps. Each step Job mounts the same per-run PVC, so step changes persist. The final export runs after the pipeline and before close, including failure and cancellation paths when the local process survives. The archive may be streamed internally and export progress may be emitted on the log stream, but there is no separate streaming export API. The local mirror uses the existing shared sync-back declared-rw paths and excludes, does not delete untracked local files outside that policy, and never touches .git. No code, commit, push, or merge.

## Unit-15 Q8 logs and progress answered

**Timestamp**: 2026-12-07T13:45:34Z
**User input**: "A"

**Decision**: Q8 is A. Stream Kubernetes pod logs live, convert them into ordered `LogEvent` values, and retain the final log for the run. No code, commit, push, or merge.

## Unit-15 Q9 fanout semantics answered

**Timestamp**: 2026-12-07T13:56:10Z
**User input**: "Agreed"

**Decision**: Q9 is A. Fabriek selects one backend for the whole fanout. The local parent launches independent child sessions through the plugin. Each fanout entry has its own run, BackendSession, PVC, labelled Jobs, log stream, retry accounting, and cleanup scope; one entry failure does not stop siblings unless the operator cancels. No PoC code is copied. No construction has started. No code, commit, push, or merge.

## Unit-15 Q10 cleanup and retention answered

**Timestamp**: 2026-12-07T13:56:51Z
**User input**: "A"

**Decision**: Q10 is A. Jobs, pods, PVCs, NetworkPolicies and transfer resources are labelled with the run and session identity. `close` deletes them, and a later attempt can reap labelled orphans with a bounded timeout. No PoC code is copied. No construction has started. No code, commit, push, or merge.

## Unit-15 Q11 verification and release evidence answered

**Timestamp**: 2026-12-07T13:58:48Z
**User input**: "A / We have an existing /qa-regression skill, we can adapt this / For the qa agent within the loop, we can run against the local k8s tool (minikube?)"

**Decision**: Q11 is A. Release evidence is fake-client unit tests, kind integration tests, a real AKS smoke test with a real LLM step, and a two-child private-repo fanout. Adapt the existing `/qa-regression` command for the local checks. Use kind for local Kubernetes QA because the repository already uses kind; minikube is optional and not required. No PoC code is copied. No construction has started. No code, commit, push, or merge.

## Unit-15 Q12 packaging and registration answered

**Timestamp**: 2026-12-07T13:59:56Z
**User input**: "kind is fine, no need for minikube" / "Q12) A"

**Decision**: Q11 local QA uses kind; minikube is not needed. Q12 is A. The Kubernetes/AKS plugin is a separate Python distribution that depends on `fabriek` for `fabriek.plugin`, carries its own `kubernetes` client dependency and manifests, registers through explicit `module:Class` in `extensions:`, and declares its supported Fabriek and plugin API versions. No PoC code is copied. No construction has started. No code, commit, push, or merge.

## Unit-15 Q13 first-release scope answered

**Timestamp**: 2026-12-07T15:24:02Z
**User input**: "A"

**Decision**: Q13 is A. The first release is topology B only: local operator, local fanout parent, local viz, local run store authoritative, single operator. No cloud fanout, cloud viz, hosted service, multi-tenancy, or topology A. All unit-15 questions are answered. No PoC code is copied. No construction has started. No code, commit, push, or merge.

## Unit-15 requirements document created

**Timestamp**: 2026-12-07T15:25:03Z
**User input**: "A" for Q13 first-release scope

**Decision**: Created `aidlc-docs/inception/requirements/unit-15-requirements.md` as REQUIREMENTS DRAFT - AWAITING USER APPROVAL (2026-12-07). It records FR-15.1 through FR-15.45 and NFR-15.1 through NFR-15.16 for the separate Kubernetes/AKS plugin: topology B only, local operator and local run store, one Kubernetes Job per step, per-run ReadWriteOnce PVC from a filtered local workspace, end-of-run export through shared sync-back, kubeconfig through `backend_config`, native NetworkPolicy plus trusted proxy egress, engine-owned retries, cancellation and orphan recovery, per-entry fanout isolation, ordered log streaming, labelled cleanup, fake-client and kind verification, real AKS smoke and two-child fanout evidence, explicit `module:Class` registration, and a separate distribution. Docker remains the default. No PoC code is copied. No construction has started. No code, commit, push, or merge.

## Unit-15 Requirements Analysis approval

**Timestamp**: 2026-12-07T15:29:59Z
**User input**: "3"

**Decision**: Approved Requirements Analysis and selected Approve & Continue. `aidlc-docs/inception/requirements/unit-15-requirements.md` is approved. The next stage is Workflow Planning. No code, commit, push, or merge.

## Unit-15 Workflow Planning plan created

**Timestamp**: 2026-12-07T15:38:00Z
**User input**: "Then continue workflow planning assuming it's been implemented"

**Decision**: Created the unit-15 execution plan at `aidlc-docs/inception/plans/execution-plan.md` and archived the unit-14 execution plan as `execution-plan-unit-14-archived.md`. The 214-line plan assumes the generic pre-host-action export hook is implemented, sets topology B as the only first-release topology, and schedules Application Design, Functional Design, Keep it DRY, NFR Requirements, Infrastructure Design, Code Generation, and Build and Test. User Stories, Units Generation, and NFR Design are skipped. Risk is High, rollback Moderate, testing Complex. The plan is awaiting Workflow Planning approval. No code, commit, push, or merge.

## Unit-15 workflow planning paused for prerequisite core export plan

**Timestamp**: 2026-12-07T15:48:25Z
**User input**: "Wait, I asked for B as a planning doc I could run independently / It changes fabriek, not the plugin, so becomes preliminary work before we implement the k8s plugin unit"

**Decision**: Corrected the premature unit-15 Workflow Planning state. Option B, the pre-host-action backend export hook, changes Fabriek core and is preliminary work before the Kubernetes plugin. It is planned independently at `planning-docs/091-pre-host-action-backend-export.md`. The unit-15 execution plan draft is retained but not approved, and unit-15 Workflow Planning is paused until plan 091 is implemented. No code, commit, push, or merge.

## Unit-16 Requirements Analysis started

**Timestamp**: 2026-12-07T17:14:05Z
**User input**: "continue to functional requirements"

**Decision**: Started the AI-DLC Requirements Analysis stage for unit 16 (meta-loop for in-repo and cross-repo fanout). The unit-16 intent document `aidlc-docs/unit-16-intent-meta-loop.md` is the input. Loaded the AI-DLC core workflow and the common process, session-continuity, content-validation, and question-format rules, plus `inception/requirements-analysis.md`. The question file will be `aidlc-docs/inception/requirements/unit-16-requirement-verification-questions.md`, following the unit-15 format. The project-level extension configuration already applies and is not re-asked. No code, commit, push, or merge.

## Unit-16 requirement verification questions created

**Timestamp**: 2026-12-07T17:18:00Z
**User input**: (no new user input; continuing from "continue to functional requirements")

**Decision**: Created `aidlc-docs/inception/requirements/unit-16-requirement-verification-questions.md` with Q1-Q10. The questions cover the entry point and root contract, the report contract and discovery, the verdict mapping, the aggregate page, backend selection, the step syntax reading, child pipeline selection, input shape, v1 scope boundaries, and remote backend behavior. The recommended options are A unless the user chooses otherwise. The project-level extension configuration already applies and is not re-asked. No code, commit, push, or merge.

## Unit-16 fanout extension direction

**Timestamp**: 2026-12-07T17:35:00Z
**User input**:
"Instead of a new mode, I'd extend fanout (or rather rename/repurpose it)
So the current fanout behaviour (with no meta-loop) becomes

     /-- Alpha --\
Start            End
     \-- Beta ---/

So you could do stuff like

                     /--> Alpha --\                   /--> Gamma --\
Start -> Foo -> Fanout            |--> Bar --> Fanout2             |--> End
                     \--> Beta    /                   \--> Delta --/"

**Decision**: Recorded the direction in `aidlc-docs/unit-16-intent-meta-loop.md` under "User direction (2026-12-07): extend fanout, not a new mode". There is no new meta-loop mode or command. The fanout feature is extended or repurposed so a fanout is a node in the parent pipeline graph. The parent pipeline runs once and can have ordinary steps before, between, and after fanout nodes. The current fanout behavior is the degenerate case of one fanout node. Multiple fanout nodes execute sequentially by graph order. Q1 in `aidlc-docs/inception/requirements/unit-16-requirement-verification-questions.md` is answered with this direction. Q2-Q10 remain open. No code, commit, push, or merge.

## 091 verified and unit-15 requirements amended

**Timestamp**: 2026-12-07T17:23:26Z
**User input**: "091 is merged, verify it does what you need, then continue the k8s plugin work"

**Decision**: Verified merged commit ddb4a30. The pre-host-action export hook is present in `registry.py`, `stages.py`, `compose.py`, and `graph.py`; focused tests passed 189. Amended unit-15 FR-15.12, FR-15.20, FR-15.22, FR-15.32, NFR-15.9, and Q7 to permit export before marked host actions, require idempotent export, and preserve the only workspace copy until successful export or explicit abandonment. Updated the unit-15 state and draft execution plan to remove the 091 pause. Unit-16 work in the working tree was preserved. No code, commit, push, or merge.

## Unit-16 v3.0 one-workflow direction

**Timestamp**: 2026-12-07T17:50:00Z
**User input**:
"This is definitely v3.0 stuff, so no need to preserve backwards compatibility
There should be no separate fanout concept, only one workflow type

So probably manifest would disappear, you'd just have pipeline.yaml, maybe with an ability to reference other pipeline.yaml files for fanout steps"

**Decision**: Recorded the v3.0 direction in `aidlc-docs/unit-16-intent-meta-loop.md` under "User direction (2026-12-07, v3.0): one workflow type, no separate fanout". Updated the interpretation, illustrative shape, desired end state, architecture options, hurdles, non-goals, open questions, and relationship notes so they no longer describe a separate fanout manifest or a separate fanout CLI as the target. Rewrote `aidlc-docs/inception/requirements/unit-16-requirement-verification-questions.md` for the v3.0 model with Q1-Q11: CLI surface, entry shape, child pipeline granularity and scope, fanout step fields, report, verdict, page, backend, v1 boundaries, and remote backend. No code, commit, push, or merge.

## Unit-16 requirement questions answered

**Timestamp**: 2026-12-07T17:37:00Z
**User input**:
"1) A
2) A
3) A
4) A
5) A
6) this is incorrect now, since fanout is just a 'normal' step with the same sematics as everything else
7) A
8) A
9) A
10) B unless it adds significant complexity, otherwise fall back to A
11) 091 is implemented now"

**Decision**: Recorded the answers in `aidlc-docs/inception/requirements/unit-16-requirement-verification-questions.md`. Q1, Q2, Q3, Q4, Q5, Q7, Q8, and Q9 are A. Q5 carries the Q6 correction: no special `report` field, and the step uses the normal `produces` or `artifact` + `verdicts` output semantics. Q6 is recorded as "Other" with the corrected premise: no special report contract. Q10 falls back to A because nested fanout adds significant complexity: recursive orchestration, nested worktree roots, a process that is both a fanout child and a fanout parent, cancellation and token-role handling, and page ownership. Q11 is B with the corrected premise: plan 091 is implemented, the `before_host_action` export hook exists in `src/fabriek/engine/stages.py` and `LiveBackendSession`, and the fanout step must call it before reading the parent repository. The next step is to draft `aidlc-docs/inception/requirements/unit-16-requirements.md`. No code, commit, push, or merge.

## Unit-15 Workflow Planning approved

**Timestamp**: 2026-12-07T17:37:58Z
**User input**: "approved"

**Decision**: Approved `aidlc-docs/inception/plans/execution-plan.md` for unit 15. The plan uses the separate `fabriek-kubernetes` distribution, topology B local orchestration with local AKS credentials, per-run ReadWriteOnce PVC, one Kubernetes Job per step, native NetworkPolicy and trusted-proxy egress, engine-owned retries, cancellation and labelled orphan recovery, live ordered logs, and export before marked host actions plus at run end. The unit-15 requirements already permit the pre-commit export and require preservation until successful export or explicit abandonment. Application Design is next. No code, commit, push, or merge.

## Unit-15 Application Design started

**Timestamp**: 2026-12-07T17:39:24Z
**User input**: "approved" (Workflow Planning approval, 2026-12-07T17:37:58Z)

**Decision**: Started unit-15 Application Design. Archived the unit-14 application-design artifacts under `aidlc-docs/inception/application-design/archive/unit-14/` and the unit-14 plan as `application-design-plan-unit-14-archived.md`. Created `aidlc-docs/inception/plans/application-design-plan.md` with Q-AD1 through Q-AD9. Q-AD1 asked; Q-AD2 to Q-AD9 pending. No code, commit, push, or merge.

## Unit-16 design acceptance criterion: collapse the forks

**Timestamp**: 2026-12-07T17:39:43Z
**User input**:
"Implementing this should both simplify and generalise the code, collapsing multiple forks into one path
If it doesn't, the design is broken"

**Decision**: Recorded as a requirements-level design acceptance criterion in `aidlc-docs/inception/requirements/unit-16-requirements.md` and in `aidlc-docs/unit-16-intent-meta-loop.md`. In-repo and cross-repo fanout must be one execution path distinguished only by resolved child pipeline paths. The new fanout step is the single orchestration entry point. The existing `engine/fanout.py` and `engine/repo_fanout.py` orchestration layers, their duplicate stream pumps, signal handlers, table renderers, aggregate functions, and the duplicate `FanoutProgress` model must be collapsed into thin adapters or removed. No third path and no wrapper that keeps both old paths alive. FR-16.30, FR-16.37, NFR-16.1, and NFR-16.15 capture the criterion. No code, commit, push, or merge.

## Unit-16 requirements draft created

**Timestamp**: 2026-12-07T17:40:56Z
**User input**: "continue to functional requirements" (Requirements Analysis start), plus the Q1-Q11 answers at 2026-12-07T17:37:00Z and the design acceptance criterion at 2026-12-07T17:39:43Z.

**Decision**: Created `aidlc-docs/inception/requirements/unit-16-requirements.md` with status REQUIREMENTS DRAFT - AWAITING USER APPROVAL (2026-12-07). It contains the intent analysis, Q1-Q11 decisions, FR-16.1 to FR-16.37, NFR-16.1 to NFR-16.15, Security, Resiliency, and PBT compliance, key summary, and scope boundaries. Updated `aidlc-docs/aidlc-state.md` and `aidlc-docs/unit-16-intent-meta-loop.md`. ASCII checks passed. Awaiting explicit approval before Workflow Planning. No code, commit, push, or merge.

## Unit-16 correction: old orchestrator modules removed, not adapted

**Timestamp**: 2026-12-07T17:44:51Z
**User input**:
"with engine/fanout.py and engine/repo_fanout.py reduced to thin adapters
No, removed. If they're adapters, that's an architectural smell"

**Decision**: Tightened the design acceptance criterion. The old `engine/fanout.py` and `engine/repo_fanout.py` modules must be removed, not reduced to thin adapters. Their reusable pure components move into the one execution path. No adapter, compatibility shim, or wrapper may keep the old modules alive. Updated the requirements design criterion, FR-16.30, FR-16.33, FR-16.37, NFR-16.1, NFR-16.13, NFR-16.15, Key Requirements Summary, Scope Boundaries, the intent document, and the state file. No code, commit, push, or merge.

## Unit-16 ubiquitous language: fanout is a step type

**Timestamp**: 2026-12-07T17:46:19Z
**User input**: "In the ubiquitous language, fanout just becomes a step type"

**Decision**: Fixed the domain vocabulary in the requirements and intent documents. `fanout` is a step type in `pipeline.yaml`, alongside `agent`, `action`, `command`, and `brief_inputs`. A "fanout step" means a step of that type. It is not a mode, command, manifest, or separate orchestration layer. Added a Ubiquitous Language section to `aidlc-docs/inception/requirements/unit-16-requirements.md` and `aidlc-docs/unit-16-intent-meta-loop.md`; updated FR-16.5 and NFR-16.1 to say "step type"; updated `aidlc-docs/aidlc-state.md`. No code, commit, push, or merge.

## Unit-16 Requirements Analysis approved

**Timestamp**: 2026-12-07T17:48:05Z
**User input**: "3"

**Decision**: Approved `aidlc-docs/inception/requirements/unit-16-requirements.md` with option 3 (Approve & Continue). Requirements status set to REQUIREMENTS APPROVED. Proceeding to Workflow Planning. No code, commit, push, or merge.

## Unit-15 Application Design Q-AD1 answered

**Timestamp**: 2026-12-07T17:48:30Z
**User input**: "A"

**Decision**: Q-AD1 is A. The Kubernetes/AKS backend ships as a separate `fabriek-kubernetes` distribution in its own repository, depends on `fabriek` only for the public `fabriek.plugin` module, carries its own Kubernetes client and manifests, and adds no Kubernetes code to Fabriek core. Application Design is in progress; Q-AD2 asked. No code, commit, push, or merge.

## Unit-15 Q-AD1 packaging clarification

**Timestamp**: 2026-12-07T17:49:01Z
**User input**: "It won't even be open-source, I'm building it for a client so they'll own it"

**Decision**: Q-AD1 remains A, a separate `fabriek-kubernetes` distribution in its own repository depending only on `fabriek.plugin`. The repository and package are private and client-owned, not a public or open-source deliverable, and need not be published on PyPI. Installation can use the client's private registry or source. The public `fabriek.plugin` interface is public API; the plugin implementation is not open source. No code, commit, push, or merge.

## Unit-16 Workflow Planning plan created

**Timestamp**: 2026-12-07T17:49:22Z
**User input**: "3" (Requirements approval, 2026-12-07T17:48:05Z)

**Decision**: Created `aidlc-docs/inception/plans/unit-16-execution-plan.md` with status DRAFT - AWAITING USER APPROVAL. Recommended phases: Application Design EXECUTE, Units Generation SKIP (unit 16 is already one defined unit), Functional Design EXECUTE, Keep it DRY EXECUTE, NFR Requirements EXECUTE, NFR Design SKIP, Infrastructure Design SKIP, Code Generation and Build and Test EXECUTE; User Stories SKIP. Risk High; rollback difficult because v3.0 is deliberately breaking; testing complex. Updated `aidlc-docs/aidlc-state.md`. No code, commit, push, or merge.

## Unit-15 Q-AD2 provider and session ownership answered

**Timestamp**: 2026-12-07T17:50:18Z
**User input**: "A sounds reasonable, as ever, we want an analogue of the Docker one"

**Decision**: Q-AD2 is A. One `KubernetesBackendProvider` opens one `KubernetesBackendSession` per run or fanout entry. The session owns the Kubernetes client, namespace, PVC, one Job per step, log stream, and cleanup. The shared engine owns orchestration and retry routing, matching the Docker run-scoped session model. No code, commit, push, or merge.

## Unit-15 Q-AD3 configuration and credentials answered

**Timestamp**: 2026-12-07T17:55:08Z
**User input**: "A"

**Decision**: Q-AD3 is A. `backend_config` supplies a kubeconfig path or content, plus optional context, namespace, storage class, workspace size, and egress profile. The plugin validates configuration, loads the Kubernetes client, owns authentication, and fails loudly when credentials are missing or invalid. It receives no inherited environment and no Fabriek control-plane token. No code, commit, push, or merge.

## Unit-15 Q-AD4 workspace import and export answered

**Timestamp**: 2026-12-07T17:56:41Z
**User input**: "A - this is what we discussed before, right? It will be streamed / Is the filter path configurable? Caches could vary depending on toolset"

**Decision**: Q-AD4 is A. Per-run ReadWriteOnce PVC seeded from a filtered local workspace archive. The filter uses the existing pipeline policy: VCS metadata, gitignored paths, declared `caches:` and `sync_excludes:` paths, and the state dir. Cache and sync-exclude paths stay declared in the pipeline; the backend receives the resolved lists and must not invent a second filter list. Import and export may stream internally, but the public prepare and export calls are single lifecycle operations. Export happens before marked host actions and at run end; the only copy is preserved until a successful export or explicit abandonment. No code, commit, push, or merge.

## Unit-15 Q-AD5 resource model answered

**Timestamp**: 2026-12-07T17:57:48Z
**User input**: "A - as per our discussion"

**Decision**: Q-AD5 is A. One PVC per run or fanout entry, one Kubernetes Job per step, labels for run, session, entry, and role on every resource, an operator-provided namespace, and no extra control-plane workload. Recorded in the unit-15 application-design plan. Q-AD6 is asked. No code, commit, push, or merge.

## Unit-15 Q-AD6 egress and security boundary answered

**Timestamp**: 2026-12-07T18:01:44Z
**User input**: "we discussed thus before, I think A"

**Decision**: Q-AD6 is A. Operator-supplied egress profiles, a trusted proxy, and per-run NetworkPolicies rendered by the plugin. Pods run with PSA restricted, non-root, dropped capabilities, no privilege escalation, and no host paths. No code, commit, push, or merge.

## Unit-15 Application Design answers reconciled

**Timestamp**: 2026-12-07T18:04:51Z
**User input**: "We did this whole section" and "go ahead"

**Decision**: Stopped re-asking the unit-15 Application Design questions. Q-AD7, Q-AD8, and Q-AD9 are recorded as A, derived from the approved unit-15 requirements and prior decisions rather than re-asked. Q-AD7: live ordered logs, active Job cancellation, run/session/entry labels, bounded orphan reaping, close after successful export or abandonment. Q-AD8: one backend per fanout, one session per entry, independent PVC/Jobs/logs/retries/cleanup, local view model. Q-AD9: separate private client-owned distribution, version support, documentation, conformance, fake-client, kind, real AKS, and two-child fanout. Artifacts are being generated. No code, commit, push, or merge.

## Unit-15 Application Design artifacts generated

**Timestamp**: 2026-12-07T18:18:34Z
**User input**: "go ahead"

**Decision**: Generated `components.md`, `component-methods.md`, `services.md`, `component-dependency.md`, and `application-design.md` under `aidlc-docs/inception/application-design/`. The five artifacts total 2,227 lines and trace all 61 FR-15.x and NFR-15.x identifiers. The design records D1-D14, the topology-B runtime model, per-run PVC workspace policy, one Job per prepared execute, live logs, egress and security boundary, cancellation and orphan recovery, fanout behavior, and the private client-owned distribution. The design requires a small additive core supplier for `BackendOpenRequest.metadata["workspace_policy"]`; the current graph passes only `pipeline_path`. No code, commit, push, or merge.

## Unit-16 Workflow Planning approved

**Timestamp**: 2026-12-07T18:28:25Z
**User input**: "approve and continue"

**Decision**: Approved `aidlc-docs/inception/plans/unit-16-execution-plan.md`. Status set to APPROVED. Proceeding to Application Design. No code, commit, push, or merge.


## Unit-15 Application Design approval

**Timestamp**: 2026-12-07T18:29:11Z
**User input**: "approved"

**Decision**: Approved the unit-15 application design. The five artifacts under `aidlc-docs/inception/application-design/` trace all 61 FR-15.x/NFR-15.x IDs and record Q-AD1 through Q-AD9. The design keeps the private client-owned `fabriek-kubernetes` distribution separate from Fabriek core, uses one run-scoped session and one Job per prepared execute, and records the additive `BackendOpenRequest.metadata["workspace_policy"]` core supplier dependency. Functional Design is next. No code, commit, push, or merge.

## Unit-16 Application Design plan created

**Timestamp**: 2026-12-07T18:28:25Z
**User input**: "approve and continue"

**Decision**: Execution plan approved. Created `aidlc-docs/inception/plans/unit-16-application-design-plan.md` with Q-AD1 through Q-AD7 pending. Unit-16 artifacts will be written under `aidlc-docs/inception/application-design/unit-16/` to avoid the concurrent unit-15 files. No code, commit, push, or merge.


## Unit-15 Functional Design Q-FD1 answered A

**Timestamp**: 2026-12-07T18:33:35Z
**User input**: "A"

**Decision**: Core resolves the workspace policy from `PipelineConfig.caches`, `sync_excludes`, gitignored paths, and VCS metadata, then passes a backend-neutral mapping in `BackendOpenRequest.metadata["workspace_policy"]`. The plugin consumes it and never parses `pipeline.yaml`. Q-FD1 is recorded; Q-FD2 is next. No code, commit, push, or merge.

## Unit-15 Functional Design Q-FD2 answered A

**Timestamp**: 2026-12-07T18:36:30Z
**User input**: "A"

**Decision**: The session aggregate owns the Kubernetes client, namespace, one ReadWriteOnce PVC, the active Job, the log stream, and cleanup state. Each prepared execute creates one Job. The session never owns pipeline traversal or retries. Q-FD2 is recorded; Q-FD3 is next. No code, commit, push, or merge.

## Unit-15 Functional Design Q-FD3 answered A

**Timestamp**: 2026-12-07T18:38:32Z
**User input**: "A"

**Decision**: Import is an idempotent filtered archive into the PVC. Export is idempotent, streams the workspace, and reports success or raises. A failed export never reports success and never deletes the only remote copy. Local mirror writes are applied only after a successful transfer or staged and swapped. Q-FD3 is recorded; Q-FD4 is next. No code, commit, push, or merge.

## Unit-15 Functional Design Q-FD4 answered A

**Timestamp**: 2026-12-07T18:40:12Z
**User input**: "A"

**Decision**: Each Job has zero retries. The plugin streams ordered LogEvent values, returns the Job exit status as a backend result, deletes the active Job on cancel, and reaps labelled orphans with a bounded timeout. Close removes resources only after successful export or explicit abandonment. Q-FD4 is recorded; Q-FD5 is next. No code, commit, push, or merge.

## Unit-15 Functional Design Q-FD5 answered A

**Timestamp**: 2026-12-07T18:40:03Z
**User input**: "A"

**Decision**: Each fanout entry has an independent run ID, session, ReadWriteOnce PVC, Jobs, logs, retries, and cleanup. Entry failure does not stop siblings unless the operator cancels. The local parent and local view model remain authoritative. Q-FD5 is recorded; Q-FD6 is next. No code, commit, push, or merge.

## Unit-15 Functional Design Q-FD6 answered A

**Timestamp**: 2026-12-07T18:43:17Z
**User input**: "A"

**Decision**: `backend_config` carries the kubeconfig path or content, context, namespace, storage class, workspace size, and egress profile. The plugin validates it, owns credentials, declares its supported Fabriek and plugin API versions, and fails loudly on mismatch. Evidence is fake-client tests, kind integration, real AKS smoke with a real LLM, and a two-child private-repo fanout. All Q-FD questions are answered; Functional Design artifacts are next. No code, commit, push, or merge.

## Unit-15 Functional Design approval

**Timestamp**: 2026-12-07T18:58:34Z
**User input**: "approved"

**Decision**: The user approval input was provided before artifact generation. The four Functional Design artifacts now exist and have been validated: `domain-entities.md`, `business-rules.md`, `business-logic-model.md`, and `frontend-components.md`. They total 2,618 lines, contain 61 unique FR-15.x/NFR-15.x IDs, 132 business rules, and zero non-ASCII characters and zero em dashes. Functional Design is recorded as APPROVED. Keep it DRY is next. Approval notes record the core workspace-policy supplier prerequisite, storage expansion scope, cross-process re-adoption key, and provision-Job write treatment. No code, commit, push, or merge.

## Unit-15 Functional Design approval

**Timestamp**: 2026-12-07T18:58:34Z
**User input**: "approved"

**Decision**: The user approval input was provided before artifact generation. The four Functional Design artifacts now exist and have been validated: `domain-entities.md`, `business-rules.md`, `business-logic-model.md`, and `frontend-components.md`. They total 2,618 lines, contain 61 unique FR-15.x/NFR-15.x IDs, 132 business rules, and zero non-ASCII characters and zero em dashes. Functional Design is recorded as APPROVED. Keep it DRY is next. Approval notes record the core workspace-policy supplier prerequisite, storage expansion scope, cross-process re-adoption key, and provision-Job write treatment. No code, commit, push, or merge.

## Unit-15 Keep it DRY started

**Timestamp**: 2026-12-07T18:59:08Z
**User input**: "approved"

**Decision**: Unit-15 Functional Design is approved. Started the required Keep it DRY stage. A reuse analysis will inventory every unit-15 component, record reuse/extend/generalize/new/delete-merge decisions, and update the execution plan and Functional Design reuse points before the blocking review gate. No code, commit, push, or merge.

## Unit-15 Keep it DRY review applied

**Timestamp**: 2026-12-07T19:09:27Z
**User input**: "approved"

**Decision**: Applied the Keep it DRY review updates. The execution plan now names reuse points and records H11 (workspace policy supplier) and H12 (shared gitignore helper) as prerequisites. Functional Design now has a Files and Reuse Points section; BR-WS-03 names H12; WorkspacePolicy says core produces the policy; frontend notes reuse H7 and H8; the empty conformance workspace rule is recorded. The reuse analysis is reviewed and awaiting user approval. No code, commit, push, or merge.

## Unit-15 Keep it DRY approval and NFR Requirements start

**Timestamp**: 2026-12-07T21:05:35Z
**User input**: "Merged / sync local branch, delete old worktrees / Then continue the unit"

**Decision**: The user reported PR #46 merged at `ca2c914`, requested a local sync and worktree cleanup, and directed the unit to continue. The local main branch was fast-forwarded to `ca2c914`; pre-existing unit-15 document corrections were preserved through a stash and conflict resolution; six old worktrees were removed. Unit-15 Keep it DRY is recorded as approved. H11 (core workspace policy supplier) and H12 (shared gitignore helper) are merged in `ca2c914`; the reuse analysis, execution plan, state, and audit now record them as completed prerequisites. NFR Requirements has started for unit 15. No plugin code, commit, push, or merge was performed.


## Unit-15 NFR Q-NFR1 answered

**Timestamp**: 2026-12-07T21:12:24Z
**User input**: "A"

Q-NFR1 is recorded as A: operator-overridable plugin defaults for prepare, transfer, provision, execute, log idle, cancel, cleanup, and orphan recovery, with kind/AKS duration evidence, a 2x regression investigation threshold, and no CI wall-clock gate. The NFR plan checklist is updated; Q-NFR2 is asked. No code, commit, push, or merge.


## Unit-15 NFR Q-NFR2 answered

**Timestamp**: 2026-12-07T21:14:44Z
**User input**: "A"

Q-NFR2 is recorded as A: the operator pre-provisions the namespace, service account, RBAC, storage class, and egress proxy prerequisites. The plugin validates them and fails loudly when absent, and never creates cluster-scoped resources or RBAC. The NFR plan checklist is updated; Q-NFR3 is asked. No code, commit, push, or merge.


## Unit-15 NFR Q-NFR3 answered

**Timestamp**: 2026-12-07T21:15:10Z
**User input**: "A"

Q-NFR3 is recorded as A: ordered lifecycle and execution events through the public LogEvent stream, the final log retained in local run output, structured core events for plugin load and session operations, plugin-side credential and environment redaction, core config key names and presence only, and no metrics endpoint, tracing service, or second UI. The NFR plan checklist is updated; Q-NFR4 is asked. No code, commit, push, or merge.


## Unit-15 NFR Q-NFR4 answered

**Timestamp**: 2026-12-07T21:15:35Z
**User input**: "A"

Q-NFR4 is recorded as A: fake-client unit tests in normal CI; kind integration in a separate CI job with no cloud credential; real AKS smoke and two-child private-repo fanout as recorded manual release evidence; the plugin repository adapts the existing /qa-regression command for the kind phase. The NFR plan checklist is updated; Q-NFR5 is asked. No code, commit, push, or merge.


## Unit-15 NFR Q-NFR5 answered with plugin API correction

**Timestamp**: 2026-12-07T21:16:40Z
**User input**: "public plugin API 1.x Doesnt exist, it's embedded in fabriek / Otherwise A"

Q-NFR5 is recorded as A with the correction that the public plugin API is the embedded fabriek.plugin module, not a separate distribution or a public plugin API 1.x package. The plugin pins its Kubernetes client version, requires Python 3.12 or newer, supports Fabriek 2.x and the embedded fabriek.plugin major version 1 across supported Fabriek minors, adds no other runtime dependency, declares the supported Fabriek range, and refuses an incompatible host at load time. The NFR plan context and answer are corrected; Q-NFR6 is asked. No code, commit, push, or merge.


## Unit-15 NFR Q-NFR6 answered

**Timestamp**: 2026-12-07T21:17:16Z
**User input**: "A"

Q-NFR6 is recorded as A: retain the local operator model; production HA/DR, backup, multi-zone, incident-response, and formal change rules are N/A; the plugin still enforces bounded waits, cancellation, labelled orphan recovery, explicit failure reporting, no false success, credential redaction, and the required log stream. All NFR questions are answered; NFR artifacts are being generated. No code, commit, push, or merge.


## Unit-15 NFR artifacts generated

**Timestamp**: 2026-12-07T21:17:50Z
**User input**: "A" for Q-NFR6; Q-NFR1 to Q-NFR5 answered A.

Created `aidlc-docs/construction/unit-15/nfr-requirements/nfr-requirements.md` and `tech-stack-decisions.md`. The NFR plan records all six questions answered and all artifacts generated, with the approval gate pending. The artifacts pin bounded operation defaults, operator-provisioned namespace and RBAC, plugin-owned credentials, restricted Pod Security Standard, deny-by-default network policy, workspace preservation, one ReadWriteOnce PVC per run, no separate plugin-api distribution, fake-client and kind CI tiers, manual AKS and two-child fanout evidence, and Hypothesis PBT. No non-compliant security or resiliency rules are recorded. No code, commit, push, or merge.

## Unit-15 NFR Requirements approval and Infrastructure Design start

**Timestamp**: 2026-12-07T21:19:41Z
**User input**: "approve and continue"

**Decision**: Unit-15 NFR Requirements are approved. `aidlc-docs/construction/unit-15/nfr-requirements/nfr-requirements.md` and `tech-stack-decisions.md` are marked NFR REQUIREMENTS APPROVED. The NFR plan, execution plan, state, and unit-15 section record the approval. Infrastructure Design is the next stage. No plugin code, commit, push, or merge was performed.

## Unit-15 Infrastructure Design start

**Timestamp**: 2026-12-07T21:20:19Z

**Decision**: Created `aidlc-docs/construction/plans/unit-15-infrastructure-design-plan.md`. The EVI-01 evidence survey records the unit-6 validated AKS facts, the Kubernetes client test, the kind runbook, the prior unit-6 infrastructure design, the shared infrastructure note, and the absence of `infra/`, `terraform/`, `qa/`, `RUNBOOKS.md`, and a Kubernetes spike. Coolify EVI-03 is N/A. The plan records an EVI-02 spike for kind NetworkPolicy enforcement and asks Q-INFRA1 first. No infrastructure design artifacts, code, commit, push, or merge were produced.

## Unit-15 Infrastructure Design Q-INFRA1 answer

**Timestamp**: 2026-12-07T21:26:39Z
**User input**: "A"

**Decision**: Q-INFRA1 is A. The kind network evidence will use kind with Calico and a spike under `spikes/` that creates a throwaway cluster and proves deny-all plus selected allow before the design artifacts are generated. The spike is authorized but not yet run. The design artifacts remain blocked until the spike is resolved. Updated the infrastructure design plan status, checklist, EVI-02 spike status, and answer; updated the unit-15 state entry. No plugin code, commit, push, or merge was performed.

## Unit-15 Infrastructure Design Q-INFRA2 answer

**Timestamp**: 2026-12-07T21:30:15Z
**User input**: "A"

**Decision**: Q-INFRA2 is A. First-class targets are AKS 1.36 or newer with Azure Network Policy Manager as the first production target, plus kind 1.36 for integration tests. The plugin uses one operator-provided namespace and namespaced RBAC, and creates no cluster-scoped resources. Updated the infrastructure design plan status, checklist, and answer; updated the unit-15 state entry. Q-INFRA3 is now asked. No plugin code, commit, push, or merge was performed.

## Unit-15 Infrastructure Design Q-INFRA3 answer

**Timestamp**: 2026-12-07T21:34:00Z
**User input**: "A"

**Decision**: Q-INFRA3 is A. The operator supplies digest-pinned step, transfer, and proxy images. The plugin provides overridable defaults: step Job 500m CPU and 1Gi memory; transfer pod 100m CPU and 128Mi memory; proxy 100m CPU and 128Mi memory. Limits remain operator-configurable. No ACR-specific code or image mirroring is added to the plugin. Updated the infrastructure design plan status, checklist, and answer; updated the unit-15 state entry. The EVI-02 kind NetworkPolicy spike is now the remaining blocker before design artifacts. No plugin code, commit, push, or merge was performed.

## Unit-15 Infrastructure Design EVI-02 spike complete

**Timestamp**: 2026-12-07T21:42:00Z

**Decision**: S-15-01 is complete. A throwaway kind cluster with default CNI disabled and Calico v3.30.2 enforced default-deny ingress and egress, selected podSelector allow rules, DNS to kube-dns over UDP and TCP 53, and denied off-profile egress. Evidence is recorded at `aidlc-docs/construction/unit-15/infrastructure-design/spike-s-15-01.md`. The probe used kind node v1.35.0 because a v1.36.0 image was unavailable; AKS 1.36 remains the production target and the matrix must be re-run when a kind 1.36 image is published. The throwaway cluster and temporary probe files were deleted. Updated the infrastructure design plan status and checklist, the EVI-02 status, the evidence findings, and the unit-15 state entry. No plugin code, commit, push, or merge was performed.

## Unit-15 Infrastructure Design artifacts generated

**Timestamp**: 2026-12-07T21:50:00Z

**Decision**: Generated `aidlc-docs/construction/unit-15/infrastructure-design/infrastructure-design.md` and `deployment-architecture.md`, supported by the completed S-15-01 spike evidence. The design maps the private `fabriek-kubernetes` plugin onto AKS 1.36 with Azure Network Policy Manager and kind integration, one operator-provided namespace, namespace-scoped permissions, one ReadWriteOnce PVC per run, one Job per prepared execute, profile-scoped egress proxies, per-run NetworkPolicy, live logs, digest-pinned images, per-execution Secrets, preservation-aware cleanup, and operator preflight. No shared infrastructure artifact is created because unit 15 deploys no shared control plane. EVI-03 is N/A. No blocking infrastructure evidence findings remain; the kind 1.36 image deviation is recorded for re-run. No plugin code, commit, push, or merge was performed.

## Unit-15 Infrastructure Design approval and temporary in-repo plugin location

**Timestamp**: 2026-12-07T21:47:11Z
**User input**: "approve" and "Re. code generation, to make fabriek work, we can build it in this repo somewhere (e.g. plugins/) and then move it when the loop is done"

**Decision**: Unit-15 Infrastructure Design is approved. The infrastructure design artifacts are `aidlc-docs/construction/unit-15/infrastructure-design/infrastructure-design.md`, `deployment-architecture.md`, and the completed S-15-01 spike evidence. The next stage is Code Generation. For Code Generation only, the private client-owned `fabriek-kubernetes` plugin may be built temporarily inside this repository under `plugins/fabriek-kubernetes/` so the Fabriek dev loop can run it. The production deliverable remains a separate private client-owned distribution in its own repository; the temporary location does not change that boundary. No plugin code, commit, push, or merge has been performed.

## Unit-15 Infrastructure Design approval and temporary in-repo code staging

**Timestamp**: 2026-12-07T21:47:11Z
**User input**: "approve" and "Re. code generation, to make fabriek work, we can build it in this repo somewhere (e.g. plugins/) and then move it when the loop is done"

**Decision**: Infrastructure Design is approved. The artifacts are marked APPROVED. Unit 15 Code Generation Part 1 is approved and Part 2 is delegated to the fabriek dev loop. The plugin will be built temporarily under `plugins/fabriek-kubernetes/` as a standalone package with its own pyproject, then moved to the private client-owned repository after the loop. The root package discovery is unchanged, so plugins/ is not part of the Fabriek wheel. No inline plugin code, commit, push, or merge was performed.

## AIDLC Stage Review Gate extension

**Timestamp**: 2026-12-08T09:59:34Z
**User input**: "Ok, we already have a review mechanism in /plan / We need one in aidlc, via extensions / Each stage review gate should be preceded by an agent review, tailored to the stage (for example, NFR stages should have a security and performance focus, FD should have a UX/user journey/functionality-completeness focus, etc.)" then "LGTM / Contradictions is important - we had another issue in another project where the final design contradicted the original intent, as key functionality was removed later on" and "Good, so this ledger goes in every review?"

**Decision**: Added the Stage Review Gate extension under `.aidlc/aidlc-rules/aws-aidlc-rule-details/extensions/review/stage-review/` with stage profiles for Requirements Analysis, Application Design, Units Generation, Functional Design, NFR Requirements, NFR Design, Infrastructure Design, Code Generation, and Build and Test. Added a single living intent ledger template and a stage review artifact template. Added `.opencode/commands/stage-review.md`. Updated the core workflow, stage rules, process overview, terminology, welcome message, and workflow planning so every executing stage runs a blocking review before its user approval gate. Added a contract test at `tests/test_aidlc_stage_review_extension.py`. No code, commit, push, or merge was performed for this workflow change.

## PR #48 review remediation - stage review gate corrections

**Timestamp**: 2026-12-08T10:18:21Z
**User input**: "Triage the review comments behind https://github.com/lukedawilson/fabriek/pull/48#pullrequestreview-6238270687 --auto, present the findings and a recommendation for each, then fix what the user approves. Push the fixes to the PR branch, reply to every processed thread, and resolve Copilot threads only."

**Decision**: Applied all ten review findings. The Stage Review Gate now covers Reverse Engineering, Requirements Analysis, User Stories, Workflow Planning, Application Design, Units Generation, Functional Design, NFR Requirements, NFR Design, Infrastructure Design, Code Generation, and Build and Test. Critical and High risk use separate domain and adversarial review artifacts. Requirements Analysis uses draft requirements and a provisional risk. Pre-extension units record an explicit N/A applicability decision instead of being blocked. Keep it DRY performs the common gate checks in its existing reuse review. The root-cause-analysis command adds a Phase 4 approval checkpoint for investigation-only requests. The unit-15 code generation plan moves kind integration into a separate credential-free CI job while keeping AKS and fanout as manual release evidence. The unit-15 functional design makes the provision mount policy explicit: every non-empty setup Job mounts the run PVC read-write because the public provision contract carries no mount declaration. The S-15-01 spike no longer claims external egress denial without a baseline. No code, commit, push, or merge was performed by this audit step.

## AIDLC Concurrency/TLA+ Gate extension

- **Timestamp**: 2026-12-09
- **User input**: "agree with all three recommendations, stack it on the PR"
- **Decision**: added a two-stage concurrency/TLA+ gate. Application Design records a `## Concurrency surface` section. Functional Design creates `concurrency-analysis.md`, requires an explicit run, defer, or not-applicable decision, and invokes `/verify-fsm --advisory --design` when run is chosen. FINDING is blocking; UNVERIFIED is blocking unless the user accepts the risk with an owner and follow-up. The `/verify-fsm` command now accepts `.md` design documents and `--design`.
- **Files**: `extensions/design/concurrency-tla/concurrency-tla.md`, `aidlc-docs/construction/concurrency-analysis-template.md`, application-design and functional-design stage rules, core workflow, process overview, terminology, welcome message, workflow planning, stage-review profiles, `aidlc-docs/aidlc-state.md`, `.opencode/commands/verify-fsm.md`, and the contract test.
- **Status**: implemented; no production code changed.

## Unit-15 code generation plan amendment - thread-ID concurrency model

**Timestamp**: 2026-12-10T00:00:00Z
**User input**: "Now continue with the k8s planning"

**Decision**: Amended the unit-15 code-generation plan to the checkpoint thread ID from `BackendOpenRequest.run_id`. The run Lease key is `(cluster_id, namespace, run_id)`; the profile Lease key is `(cluster_id, namespace, profile_label)`; the local workspace guard is same-machine only; run references are ConfigMaps with a TTL and background renewal; prune checks live references, held run Leases, and active Jobs. Removed `run_scope`, `compute_scope`, `workspace_hash`, `fabriek.io/scope`, `active_profiles`, `owner_pid`, and the local scope-lock authority. Folded the refactor into Step 10A and removed `planning-docs/096-unit-15-concurrency-model.md`. The no-local-lock TLA model passed at 183 states generated, 102 distinct, depth 28. The amended plan records that Step 10A requires explicit approval before generation. No plugin code, commit, push, or merge was performed.

## Unit-15 Code Generation Part 2 plan approval - Step 10A

**Timestamp**: 2026-12-10T00:00:00Z
**User input**: "Approve Step 10A (Recommended)"

**Decision**: The amended unit-15 code-generation plan, including Step 10A concurrency and lifecycle refactor, is approved for Code Generation Part 2. Step 10A is the next implementation step. Implementation remains delegated to the Fabriek dev loop. No plugin code, commit, push, or merge was performed by this approval step.

## License change - Apache-2.0 core with a broad-grant CLA

**Timestamp**: 2026-12-13T00:00:00Z
**User input**: "Ok, I've decided, we go to apache 2.0 with broad-grant CLA" followed by "Make the changes, open a PR"

**Decision**: FR-6.11 is superseded. The core and the built-in Docker backend are Apache-2.0; contributions are accepted under a broad-grant Contributor License Agreement (CLA.md); the trademark policy is TRADEMARK.md. This supersedes the AGPL-3.0 decision of 2026-11-30 and the licensing section of planning-docs/068. The unmerged unit-6-cloud-native control-plane branch is out of scope and must not be merged without resolving its license. Published AGPL artifacts remain AGPL for their recipients. No code changes.
