# Security assurance tooling beyond the fixed baseline: Software Selection

Working document for selecting the additional security-assurance tooling for
this repo: deeper static analysis, LLM-driven source exploration, and
agent-driven dynamic testing. Process: structured software selection
(Phase 1 criteria, Phase 2 longlist, Phase 3 community verification,
Phase 4 shortlist, Phase 5 optional test, Phase 6 recommendation). Every
phase ends in a user gate.

Opened 2027-01-01. Phase 1 status: awaiting gate.

Canonical working copy lives here in `planning-docs/`. Phase 6 outputs
(`spikes/<name>-test-plan.md`, `spikes/<name>-spike/`,
`spikes/<name>-spike-results.md`) are written when that phase is reached.

## Phase 1: Project Context and Criteria

### What triggered this selection

Two inputs set the scope.

1. The repo already runs a fixed static baseline in
   `.github/workflows/security.yml`: Trivy filesystem, five image builds and
   CycloneDX SBOM; CodeQL python `security-extended`; Gitleaks; zizmor. All
   actions are SHA-pinned; triggers are push, pull request, weekly schedule
   and dispatch. That stack came out of the 2026-12-03 selection
   (`spikes/2026-12-03-ci-security-tool-selection.md`). Nothing in CI does
   LLM-driven exploration or dynamic/agent-driven testing.
2. A Claude review of fabriek (summary pasted 2027-01-01) reported two
   critical host-boundary bugs that no installed tool caught: C1, an
   `mcp_servers:` entry in agent-file frontmatter becomes a host subprocess
   the SDK spawns, and the agent file is writable by an rw-mounted dev step;
   C2, sync-back follows a destination symlink and overwrites an arbitrary
   host file. Both had working proof-of-concept attacks against the real
   engine. The baseline, CodeQL `security-extended` included, missed both.
   The user's requirement: "We need to be catching these sorts of issues."

Both are semantic trust-boundary bugs: agent-writable data consumed
host-side, and a host filesystem invariant that
`shutil.copy2(..., follow_symlinks=False)` protects at the source but not at
the destination. Neither is a stock injection-sink pattern. That gap is what
the new legs must close.

### Inputs read

- User brief (2027-01-01): automated security scans, preferably in CI; must
  be OSS; this is a security-focused product; a mixture of static analysis,
  LLM-driven exploration and maybe automated/agent-driven pen-testing; it
  does not all have to be one product or setup.
- User clarifying answers (2027-01-01):
  1. Target: this repo's own CI/assurance, not a feature shipped to
     consumers.
  2. The installed stack (Trivy, CodeQL, Gitleaks, zizmor) is a fixed
     baseline; this selection adds something deeper.
  3. All three legs in scope: static analysis depth beyond CodeQL
     (custom-rule SAST, taint analysis, language coverage); LLM-driven
     exploration of the codebase for vulnerabilities (LLM SAST,
     Vulnhuntr-style); agent-driven dynamic testing (autonomous pentest
     agents).
  4. Dynamic leg: spin up a run (perhaps against this repo) and try to
     attack it.
  5. CI preferable; a mix is acceptable for anything that does not fit CI,
     pen-testing named as the example.
  6. LLM: DeepSeek. Source is OSS, so sending it anywhere is acceptable.
  7. Cost: $0 tooling budget, not counting LLM API calls.
  8. OSS: permissive preferred, copyleft "probably fine" for pure tooling.
  9. Blocking vs advisory: undecided. Proposal below.
  10. Coverage surface: undecided. Proposal below.
- Repo facts (checked 2027-01-01): first-party code is Python only
  (`src/fabriek/**`, `tools/**`, `tests/**`). `frontend/` is SCSS and
  `src/fabriek/viz/vendor/` is vendored JS; neither is first-party code.
  Five Dockerfiles (`Dockerfile`, `.dotnet`, `.dotnet-browser`, `.rust`,
  `.worker`). `pyproject.toml` is Apache-2.0, Python >= 3.12, `uv.lock`
  committed. Dogfood pipeline lives in `fabriek/pipeline.yaml` plus
  `fabriek/sdk_agents/`. Existing host-boundary tests are
  `tests/test_hostboundary.py` and `tests/test_hostboundary_integration.py`;
  e2e tests are `tests/test_e2e_fixtures.py` and `tests/test_qa_e2e.py`.
- Threat model: `docs/security.md`. Fabriek assumes an agent may do
  something unintended, including because of text it read. Defaults: no
  files, no network, no secrets, no `.git`, no Docker socket. The engine,
  LLM calls, commit action, live view and extensions run on the host. Its
  limitations section already names the weaker `setup:` container and
  networked steps.

### What is being selected

Additional tooling or stacks covering three legs on top of the fixed
baseline: (a) deeper static analysis, (b) LLM-driven source exploration,
(c) agent-driven dynamic testing of a real fabriek run. A composite of
several tools, or a fabriek pipeline used to dogfood an LLM agent on
DeepSeek, is a legitimate candidate. Criteria score the installed stack,
not one binary. The baseline alone is the floor being extended, not a
candidate.

### Hard constraints (disqualifying)

| # | Constraint | Source |
| --- | --- | --- |
| HC-1 | Every adopted component is open source under an OSI-approved licence. Permissive preferred; copyleft acceptable for pure tooling. The LLM provider itself need not be open. | User answer 8 |
| HC-2 | Tooling cost is $0/month: no paid plan, no time-limited trial, no cap that bites at a public repo with one maintainer and roughly 200 CI runs a month. LLM token spend is excluded from this ceiling. | User answer 7 |
| HC-3 | Any component that calls an LLM works against a configurable OpenAI-compatible endpoint (`https://api.deepseek.com`) and model name, or needs no LLM. No Anthropic-only, OpenAI-only or hosted-model-only dependency. | User answer 6; fabriek already calls DeepSeek through `base_url` |
| HC-4 | Runs on existing infrastructure: GitHub Actions `ubuntu-latest` with Docker for the CI legs, locally on macOS otherwise. The dynamic leg may run on schedule or dispatch, but no self-hosted runner, cluster or persistent VM to maintain. | User answers 4, 5 |
| HC-5 | Complementary to the fixed baseline: adds coverage beyond Trivy (filesystem, five images, SBOM, Dockerfile misconfig, filesystem secrets), CodeQL python `security-extended`, Gitleaks and zizmor. A check class that duplicates the baseline needs a named unique contribution. | User answer 2 |

### Soft constraints (preferences)

- SC-1 Permissive licence preferred over copyleft where two candidates are
  otherwise equal.
- SC-2 Egress is not a constraint (user answer 6): source may go to the LLM
  provider or a hosted service. Accounts and dashboards count against setup
  effort, not against eligibility.
- SC-3 Signal quality over rule count: a solo maintainer disables a noisy
  tool. Severity tuning, per-finding suppression with a written reason, and
  triage flow matter.
- SC-4 Tool count is not a cost in itself; duplicated coverage, extra
  upgrade paths and added wall time are.
- SC-5 Security is the product's differentiator: the assurance stack is
  held to a visibly strong standard; depth and breadth outrank footprint.
- SC-6 The dynamic leg attacks a real fabriek run (adversarial repo
  content, plans, agent files, prompts, filesystem state), not a mock.
- SC-7 Expensive legs (LLM, agentic) may run weekly or on dispatch rather
  than on every pull request.

### Required feature/component inventory

Static analysis depth beyond the fixed baseline
- **R1** Custom rule authoring: a confirmed bug class (for example "host-side
  copy follows a destination symlink") can be encoded as a rule that runs
  on every pull request.
- **R2** Interprocedural or cross-module analysis that can reach from
  untrusted inputs (plan files, repo files, agent frontmatter,
  `pipeline.yaml`, workflow YAML) to host-side sinks (subprocess, file
  write, Docker API, path join).
- **R3** First-party Python coverage (`src/fabriek/**`, `tools/**`,
  `tests/**`) plus config. There is no first-party TypeScript or other
  compiled language.
- **R4** Results land alongside the baseline findings (SARIF or GitHub code
  scanning), not in a separate silo.

LLM-driven exploration
- **R5** Threat-model-directed whole-repo exploration: the prompt carries
  the fabriek threat model and past findings; analysis finds cross-component
  trust-boundary bugs of the C1/C2 class, not only generic patterns.
- **R6** Runs on DeepSeek through a configurable endpoint (HC-3).
- **R7** Findings are specific and verifiable: file, line, mechanism,
  severity, ideally a runnable proof of concept or dataflow trace.
- **R8** Bounded spend and repeatability: per-run token budget or limit,
  incremental or cached analysis, resumable runs.
- **R9** Analysis runs with read-only repo access or inside a sandbox; the
  exploration agent cannot modify the repo or read secrets.
- **R10** Per-finding dismissal with a written reason.

Agent-driven dynamic testing
- **R11** Boots a real fabriek run: scratch repo, worktree, pipeline,
  Docker backend, steps through to completion or controlled failure.
- **R12** Attack classes: agent-writable input reaching the host (the C1
  `mcp_servers` class), sync-back destination symlink (C2), sandbox escape
  via mounts, Docker socket, network, egress proxy, secret-scrubbing
  bypass, pipeline self-modification, commit-action scope, extension
  loading.
- **R13** Isolated and disposable harness: resets state, leaves no
  containers or processes, cannot damage the host checkout or host files.
- **R14** Each confirmed exploit is converted into a deterministic
  regression test committed to the repo (the existing host-boundary tests
  are the pattern).
- **R15** Runs off the pull-request path (schedule or dispatch) with a
  bounded runtime.

Cross-cutting
- **R16** CI integration: a GitHub Actions workflow on `ubuntu-latest`,
  SARIF or pull-request annotations, severity threshold where applicable,
  schedule alongside push and pull request.
- **R17** Triage: deduplication across runs, per-finding disposition with a
  comment, one summary a single maintainer can act on.

Optional
- **O1** Execution-verified findings: the LLM's proposed proof of concept is
  run in the sandbox as part of the finding.
- **O2** A shared dashboard for triage and deduplication.
- **O3** Licensing report coverage for the vendored JS and SCSS front-end
  (low value).

### Design deliverables

None. This is CI and scheduled assurance tooling; no user interface, no
wireframes, no Figma work.

### Template criteria N/A for this selection

GDPR, SOC2 and ISO certifications, data residency, multitenancy, token
formats, admin UX and SDK quality for a target stack assume a SaaS platform.
Where they matter they collapse into the licence, cost and setup criteria.
Egress is explicitly not a criterion (user answer 6).

### Proposed answers to the two open questions

**Failure behaviour (question 9, proposed).**
- Every new leg starts advisory: findings go to GitHub code scanning (SARIF)
  or the run summary and do not fail a pull request, for an initial trial
  window.
- The deterministic static leg may be promoted to blocking at HIGH and
  CRITICAL after the first pass is triaged and suppression entries exist.
- The LLM exploration and agentic dynamic legs never block a pull request.
  A confirmed finding becomes a deterministic rule (R1) or regression test
  (R14), and that is what blocks future changes.
- Requirement carried over from the 2026-12-03 selection: any tool that can
  fail a build must support per-finding dismissal with a written reason
  from a repo file. A tool without this never blocks.

**Coverage surface (question 10, proposed).**
- In scope: `src/fabriek/**`, `tools/**`, `tests/**`; the Dockerfiles,
  workflow YAML, `pipeline.yaml` files and `pyproject.toml` (already largely
  covered by the baseline); the dynamic target is a full fabriek run against
  a scratch repo with the Docker backend.
- Out of scope: vendored JS in `src/fabriek/viz/vendor/`, the SCSS
  front-end, `docs/`, `planning-docs/`, `aidlc-docs/`, `brainstorming/`.

### Weighted criteria (14)

Scoring is 1-5 per criterion. A score of 2 or less on a weight-5 criterion
disqualifies a candidate. Every criterion is falsifiable from public
sources.

| ID | Criterion | Weight | Falsifiable from |
| --- | --- | --- | --- |
| C1 | Cost at this scale: $0 tooling, no paid tier or trial, no cap that bites (public repo, one maintainer, about 200 runs/month). | 5 | Pricing page, LICENSE, CI configuration |
| C2 | DeepSeek compatibility: works against a configurable OpenAI-compatible base URL and model, or needs no LLM. | 5 | Docs and config reference for provider and base URL; client code |
| C3 | Threat-model depth: finds cross-component trust-boundary bugs of the C1/C2 class, driven by a supplied threat model, not only stock injection patterns. | 5 | Rule or query catalogue; benchmark or case-study evidence; docs on supplying custom context |
| C4 | Custom rule and regression surface: a confirmed finding becomes a durable rule, prompt or scenario that runs again on every pull request. | 5 | Docs on custom rules, prompts and scenarios; example rule repositories |
| C5 | Verifiable findings and signal quality: file, line, mechanism, severity, evidence or PoC, reported precision, per-finding suppression with a reason. | 4 | Output examples, issue tracker, published precision figures, suppression docs |
| C6 | CI and runner fit: official action or documented CLI on `ubuntu-latest` with Docker; SARIF or code scanning or PR annotations; severity threshold; schedule support. | 4 | Action metadata, workflow examples, docs |
| C7 | Spend and repeatability control: token budget or per-run limit, caching or incremental mode, deterministic scenario runs, resume. | 4 | Docs on limits, caching, resume |
| C8 | Isolation and safety of the tooling itself: handles attacker-influenced content; runs in a container, VM or ephemeral runner; read-only repo access; scoped credentials; the harness cannot damage the host or exfiltrate secrets. | 4 | Sandboxing, permissions and architecture docs |
| C9 | Attack-surface coverage: Python engine, CLI, tools and tests; the full run path (sandbox boundary, egress proxy, sync-back, commit action, extensions, secret scrubbing) for the dynamic leg. | 4 | Rule catalogues, supported languages, scenario libraries, docs on running against local targets |
| C10 | Maintenance health: release within 90 days, commit cadence, issue responsiveness, own advisories, bus factor. | 3 | GitHub releases, commits, issues, advisories |
| C11 | Community and adoption: stars, contributors, use by comparable projects. | 3 | GitHub metrics, case studies |
| C12 | Triage and reporting: SARIF and JSON output, dedupe across runs, one-maintainer summary, joins the existing code-scanning alert list. | 3 | Output-format and integration docs |
| C13 | Setup and operating effort: hours to first finding, config files, upgrade path, pinning, bespoke glue. | 3 | Quickstarts, workflow examples |
| C14 | Licence: permissive (MIT, Apache-2.0, BSD) over copyleft. | 3 | LICENSE |

Weights sum to 55; maximum is 275. Scores are reported as weighted totals
and as a percentage of 275.

### Status quo note

The fixed baseline alone (Trivy, CodeQL, Gitleaks, zizmor) satisfies none of
the three new legs; it is the floor being extended, not a candidate. The
2026-12-03 selection established it and it stays as is.

## Phase 1 gate status

Approved 2027-01-01, including both proposed answers (failure behaviour and
coverage surface).

## Phase 2: Longlist

### Method and working document

All facts below were read from live sources on 2027-01-01: GitHub REST API
for repository metadata, stars, licence and latest release; repository
READMEs, docs and source files for capability claims; product docs for
pricing and licensing. No training-data claims were used. Sources are cited
per candidate.

Working document: this file in the repository.

### Two clarifications raised by the live research

**HC-3 (DeepSeek compatibility).** DeepSeek serves both an OpenAI-compatible
base URL (`https://api.deepseek.com`) and an Anthropic-format endpoint
(`https://api.deepseek.com/anthropic`), and publishes a Claude Code
integration guide. Sources:
- https://api-docs.deepseek.com/guides/anthropic_api
- https://api-docs.deepseek.com/quick_start/agent_integrations/claude_code
- https://api-docs.deepseek.com/guides

HC-3 is read as: the tool has a configurable endpoint override that can be
pointed at DeepSeek in either API dialect, or needs no LLM. A tool hard-wired
to Anthropic-hosted models with no base URL override scores 2 or lower on C2
and fails HC-3. A tool where the override is plausible but undocumented is
scored 3 and named as an open question.

**HC-1 (open source), and non-OSI rule packs.** Three licence facts found in
this phase:
- The Semgrep community rules (`semgrep/semgrep-rules`) are under the Semgrep
  Rules License v1.0, not an OSI licence
  (https://raw.githubusercontent.com/semgrep/semgrep-rules/develop/LICENSE).
- The Opengrep community rules (`opengrep/opengrep-rules`) are LGPL-2.1 plus
  the Commons Clause condition, not an OSI licence
  (https://raw.githubusercontent.com/opengrep/opengrep-rules/main/LICENSE).
- The CodeQL CLI and analysis engine are proprietary (GitHub CodeQL Terms
  and Conditions; free on public repositories); the query packs are MIT
  (https://github.com/github/codeql-cli-binaries, https://codeql.github.com,
  https://docs.github.com/en/code-security/concepts/code-scanning/codeql/codeql-cli).

Both Semgrep and Opengrep engines are LGPL-2.1 (OSI-approved). The community
rule packs are optional: for this threat model the valuable rules are
in-house anyway (C4). User decision 2027-01-01: non-OSI rule packs count
against a candidate (the C14 deduction stays) but do not disqualify it.
CodeQL stays a baseline extension and is not disqualified because it adds
no new proprietary component.

### Candidate set (15 scored)

| # | Candidate | Leg | Licence | Stars | Latest release or last push |
| --- | --- | --- | --- | --- | --- |
| S1 | Opengrep | static | LGPL-2.1 engine; rules LGPL-2.1 + Commons Clause | 3,583 | v2.3.0, 2026-12-31 |
| S2 | Semgrep CE | static | LGPL-2.1 engine; rules Semgrep Rules License v1.0 | 18,625 | v1.190.0, 2026-12-17 |
| S3 | Joern | static | Apache-2.0 | 3,743 | v4.0.722, 2026-12-29 |
| S4 | CodeQL custom query pack | static (baseline extension) | queries MIT; CLI proprietary | baseline | CodeQL already in CI at v4.39.5 |
| L1 | datadog-saist | LLM exploration | Apache-2.0 | 112 | v0.0.38, 2026-12-22 |
| L2 | ai-deep-sast (cisco-open) | LLM exploration | Apache-2.0 | 78 | no releases; pushed 2026-12-06 |
| L3 | claude-code-security-review (Anthropic) | LLM exploration | MIT | 7,554 | no tagged release; pushed 2026-12-22 |
| L4 | Vulnhuntr | LLM exploration | AGPL-3.0 | 2,854 | last push 2025-02-06 (dormant) |
| L5 | fabriek exploration pipeline (own build) | LLM exploration | repo, Apache-2.0 | n/a | to build |
| D1 | Strix | dynamic | Apache-2.0 | 83,729 | v1.8.1, 2026-12-11 |
| D2 | PentAGI | dynamic | MIT | 37,353 | v2.3.0, 2026-12-08 |
| D3 | Shannon | dynamic | AGPL-3.0 | 56,180 | v3.7.1, 2026-12-30 |
| D4 | PentestAgent | dynamic | MIT | 3,456 | v0.2.0; pushed 2026-12-30 |
| D5 | fabriek attack harness (own build) | dynamic | repo, Apache-2.0 | n/a | to build |
| D6 | PentestGPT | dynamic | MIT | 17,240 | pushed 2026-12-24 |

### Screened before scoring (no score)

| Candidate | Why it was not scored |
| --- | --- |
| SonarQube Community Build | Python analysis exists in Community Build, but taint analysis for injection flaws is a commercial-edition capability and the platform needs a server and database; does not close the depth gap over CodeQL. https://thesoftwarespotlight.com/tools/sonarqube-community-build, https://docs.sonarsource.com/sonarqube-server/2026.5/server-update-and-maintenance/release-notes |
| Bandit | Python AST pattern checks only, no taint or dataflow, no custom rule language; would score 1 on C3. https://github.com/PyCQA/bandit |
| SAIST (punk-security) | GitHub licence field is null (no licence file), so it is not OSS and fails HC-1; 35 stars. https://github.com/punk-security/SAIST |
| Achilles | LLM triage over existing scanner output; orchestrates Opengrep, gosec, osv-scanner, Trivy and Gitleaks, so it repeats the baseline and adds no discovery. https://github.com/Warzuponus/achilles |
| Icewall | 0 stars, no activity since 2026-07-17; too immature. https://github.com/boringllm/Icewall |
| CAI (Cybersecurity AI) | Repository archived 2026-08-22; licence field NOASSERTION. https://github.com/aliasrobotics/cai |
| Cairn (oritera) | AGPL-3.0 described as personal and educational use only, commercial licence on request (third-party comparison, 2026-11-13). https://www.stingrai.io/blog/open-source-ai-pentest-agents-compared-2026 |
| hackingBuddyGPT | Framework for writing LLM testing agents, not a turnkey tester; represented in the dynamic leg by PentestAgent. https://github.com/ipa-lab/hackingBuddyGPT |
| PyRIT, garak | Red-team an LLM endpoint; they do not analyse a codebase or attack a fabriek run. Possible prompt-injection helpers later. https://github.com/microsoft/PyRIT, https://github.com/NVIDIA/garak |
| Semgrep Assistant, Claude Code Security cloud, Snyk, XBOW | Proprietary; fail HC-1. |

### Longlist scores, by leg

Scoring is 1-5 per criterion; weighted total out of 275. A candidate scoring
2 or less on a weight-5 criterion (C1, C2, C3, C4) is disqualified.

#### Static analysis depth

| Candidate | C1 | C2 | C3 | C4 | C5 | C6 | C7 | C8 | C9 | C10 | C11 | C12 | C13 | C14 | Total | % | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CodeQL custom query pack | 5 | 5 | 4 | 5 | 4 | 5 | 5 | 5 | 4 | 5 | 5 | 5 | 3 | 2 | 247 | 89.8 | viable; HC-1 caveat |
| Opengrep | 5 | 5 | 4 | 5 | 4 | 4 | 5 | 5 | 4 | 5 | 4 | 4 | 4 | 3 | 243 | 88.4 | viable |
| Semgrep CE | 5 | 5 | 3 | 5 | 4 | 4 | 5 | 5 | 4 | 5 | 5 | 4 | 4 | 3 | 241 | 87.6 | viable |
| Joern | 5 | 5 | 4 | 5 | 3 | 3 | 4 | 5 | 4 | 4 | 4 | 3 | 2 | 5 | 225 | 81.8 | viable |

#### LLM-driven source exploration

| Candidate | C1 | C2 | C3 | C4 | C5 | C6 | C7 | C8 | C9 | C10 | C11 | C12 | C13 | C14 | Total | % | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| claude-code-security-review | 5 | 3 | 3 | 4 | 3 | 5 | 3 | 4 | 3 | 4 | 5 | 3 | 5 | 5 | 213 | 77.5 | viable |
| fabriek exploration pipeline | 5 | 5 | 3 | 5 | 2 | 3 | 3 | 5 | 4 | 4 | 1 | 3 | 3 | 5 | 206 | 74.9 | viable |
| datadog-saist | 5 | 4 | 3 | 3 | 3 | 3 | 3 | 4 | 4 | 4 | 3 | 4 | 3 | 5 | 200 | 72.7 | viable |
| ai-deep-sast | 5 | 5 | 3 | 4 | 3 | 3 | 2 | 4 | 4 | 3 | 2 | 3 | 3 | 5 | 197 | 71.6 | viable |
| Vulnhuntr | 5 | 4 | 3 | 2 | 3 | 3 | 2 | 4 | 3 | 1 | 4 | 2 | 3 | 4 | 172 | 62.5 | disqualified: C4 = 2 |

#### Agent-driven dynamic testing

| Candidate | C1 | C2 | C3 | C4 | C5 | C6 | C7 | C8 | C9 | C10 | C11 | C12 | C13 | C14 | Total | % | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Strix | 5 | 5 | 4 | 4 | 5 | 4 | 4 | 3 | 3 | 5 | 5 | 3 | 4 | 5 | 232 | 84.4 | viable |
| fabriek attack harness | 5 | 5 | 4 | 5 | 4 | 3 | 3 | 5 | 5 | 4 | 1 | 3 | 3 | 5 | 223 | 81.1 | viable |
| Shannon | 5 | 5 | 4 | 3 | 4 | 4 | 3 | 4 | 2 | 5 | 5 | 5 | 3 | 3 | 216 | 78.5 | viable |
| PentAGI | 5 | 5 | 4 | 3 | 3 | 2 | 4 | 2 | 3 | 4 | 5 | 3 | 2 | 5 | 198 | 72.0 | viable |
| PentestAgent | 5 | 5 | 3 | 4 | 3 | 2 | 3 | 3 | 2 | 4 | 3 | 2 | 4 | 5 | 191 | 69.5 | viable |
| PentestGPT | 5 | 3 | 3 | 2 | 2 | 2 | 2 | 3 | 2 | 4 | 5 | 2 | 3 | 5 | 166 | 60.4 | disqualified: C4 = 2 |

### Evidence per candidate

**S4 CodeQL custom query pack** (baseline extension, not a new tool).
- `.github/workflows/security.yml` already runs
  `github/codeql-action` (init and analyze) at v4.39.5 with `languages:
  python` and `queries: security-extended`.
- Custom queries are a documented feature: custom query packs plus a code
  scanning configuration file.
  https://docs.github.com/en/code-security/concepts/code-scanning/codeql/custom-queries,
  https://docs.github.com/en/code-security/tutorials/customize-code-scanning/creating-and-working-with-codeql-packs
- Licence: query packs and libraries are MIT; the CodeQL CLI and engine are
  proprietary (GitHub CodeQL Terms and Conditions), free on public
  repositories. https://codeql.github.com,
  https://github.com/github/codeql-cli-binaries,
  https://docs.github.com/en/code-security/concepts/code-scanning/codeql/codeql-cli
- Why 4 and not 5 on C3: the stock queries did not catch C1 or C2; a custom
  query has to be written for the invariant (which is the C4 strength).
- C13 = 3: QL has a real learning curve.

**S1 Opengrep**.
- LGPL-2.1 engine. https://github.com/opengrep/opengrep (LICENSE, README).
- Cross-function and cross-file taint tracking, enabled per rule with
  `taint_interfile: true` and the scan flag `--enable-interfile`.
  https://opengrep.dev/docs/rule-options/taint_interfile.html,
  https://opengrep.dev/docs/flags/enable-interfile.html,
  https://www.opengrep.dev/about.html
- Compatible with Semgrep rules; Python among the supported languages;
  self-contained binaries; quick install script.
  https://github.com/opengrep/opengrep,
  https://docs.opengrep.dev (rule syntax, taint mode)
- v2.3.0 released 2026-12-31; 3,583 stars; pushed 2027-01-01.
- Rule pack licence: LGPL-2.1 plus Commons Clause (see HC-1 note above).

**S2 Semgrep CE**.
- LGPL-2.1 engine; v1.190.0 released 2026-12-17; 18,625 stars.
  https://github.com/semgrep/semgrep
- Semgrep's own comparison: Community Edition supports single-file,
  cross-function taint (`--taint-intrafile`); inter-file taint is a Semgrep
  Pro feature. Hence C3 = 3.
  https://docs.semgrep.dev/faq/comparisons/opengrep-1
- Community rules are under the Semgrep Rules License v1.0 (not OSI).
  https://raw.githubusercontent.com/semgrep/semgrep-rules/develop/LICENSE

**S3 Joern**.
- Apache-2.0; v4.0.722 released 2026-12-29; 3,743 stars.
  https://github.com/joernio/joern
- Code property graph with Python frontend (`pysrc2cpg`, `--language
  PYTHONSRC`) and an open dataflow engine (`reachableBy`,
  `reachableByFlows`). https://docs.joern.io/frontends,
  https://docs.joern.io/frontends/python/
- Everything is a CPGQL or Scala query; no maintained rule pack for this
  threat model; needs a JVM and a CPG build step (C13 = 2, C6 = 3).

**L1 datadog-saist**.
- Apache-2.0; v0.0.38 released 2026-12-22; 112 stars; created 2026-02-18;
  README marks it as in preview.
  https://github.com/DataDog/datadog-saist
- LLM detection plus validation models; cross-file context indexing (can be
  disabled with `--skip-indexing`); SARIF output; 14 languages including
  Python.
- Providers: Anthropic, OpenAI, Google Gemini; `--openai-base-url` (base URL
  without `/v1`) and `--ai-gateway` allow OpenAI-compatible endpoints. Rules
  are fetched from a public Datadog-hosted endpoint or embedded with
  `--local-prompts`; no Datadog account needed. Repository config files
  (`code-security.datadog.yaml`) narrow paths; no custom rule authoring is
  documented (C4 = 3).

**L2 ai-deep-sast (cisco-open)**.
- Apache-2.0; 78 stars; created 2026-06-09; pushed 2026-12-06; no tagged
  releases. https://github.com/cisco-open/ai-deep-sast
- Fast scan: Semgrep plus a local Foundation-Sec-8B model through llama.cpp;
  deep scan: tree-sitter code index across 15 languages (Python included)
  plus a frontier model through a generic OpenAI-compatible client
  (`LLM_BASE_URL`, default `https://api.openai.com/v1`), so DeepSeek can be
  pointed at it.
- Outputs Markdown, JSON and JUnit XML; configurable severity threshold;
  Docker; Jenkins pipeline example.
- Custom surface: `--semgrep-config` accepts custom Semgrep rule files
  (`config/custom-secrets.yaml` ships with the repo), and guide rule sets
  (`asvs`, `codeguard`, `both`, `semgrep`) read Markdown files from
  `config/`. C4 = 4.
- Weaknesses: deep scan runs 30 minutes to 14 hours, no token budget control
  (C7 = 2), small community (C11 = 2), no GitHub Action (C6 = 3), no SARIF.

**L3 claude-code-security-review (Anthropic)**.
- MIT; 7,554 stars; pushed 2026-12-22; created 2025-08-04. No tagged
  releases; the action is used at `@main` in its own README example.
  https://github.com/anthropics/claude-code-security-review
- Composite GitHub Action that installs `@anthropic-ai/claude-code` and runs
  it; requires `claude-api-key` (README: key must be enabled for Claude API
  and Claude Code usage) and a Claude model (`claude-model`, default Opus
  5.6 per README).
- Inputs: `comment-pr`, `upload-results`, `exclude-directories`,
  `claudecode-timeout` (20 min), `run-every-commit`,
  `false-positive-filtering-instructions`,
  `custom-security-scan-instructions` (C4 = 4).
  https://raw.githubusercontent.com/anthropics/claude-code-security-review/main/action.yml
- Diff-aware: for PRs, only changed files are analysed; a per-PR cache
  marker suppresses re-runs unless `run-every-commit` is true.
- DeepSeek: no base URL input; plausible through DeepSeek's
  Anthropic-compatible endpoint and Claude Code integration guide, but not
  documented for this action (C2 = 3, open question).
- Anthropic's managed Claude Code Security cloud scanner is a separate
  proprietary product.

**L4 Vulnhuntr**.
- AGPL-3.0; 2,854 stars; last push 2025-02-06; no human commits in 365 days
  (RepoRadar, 2026-11-26); requires Python 3.10.
  https://github.com/protectai/vulnhuntr,
  https://reporadar.ai/protectai/vulnhuntr
- Entry-point-driven zero-shot LLM discovery for Python repositories; LLM
  choices `claude`, `gpt`, `ollama`; custom endpoints via
  `ANTHROPIC_BASE_URL`; prompts live in `vulnhuntr/prompts.py` (no rule
  files). README warns about unbounded cost.
- Disqualified on C4 = 2: no supported custom rule or scenario surface.

**L5 fabriek exploration pipeline** (own build).
- Candidate shape: a fabriek pipeline whose agent step has a read-only repo
  mount and a prompt carrying `docs/security.md` plus known findings, run on
  DeepSeek (repo default `openai/deepseek-flash`, `base_url:
  https://api.deepseek.com`, `api_key_env`), triggered by schedule or
  dispatch in GitHub Actions.
- Trust properties come from the product's own model (`docs/security.md`):
  Docker sandbox, no network by default, read-only mounts, per-step secrets.
- Weaknesses: findings are prose (C5 = 2, C12 = 3); no spend control beyond
  `max_attempts` (C7 = 3); no external community (C11 = 1); detection
  evidence is zero until Phase 5.

**D1 Strix**.
- Apache-2.0; 83,729 stars; v1.8.1 released 2026-12-11; created 2025-08-05.
  https://github.com/usestrix/strix
- Autonomous agents in a Kali-based Docker sandbox with HTTP interception
  proxy, browser, shell and Python runtime; targets include a local
  directory, a repo, a web app, an IP or an API spec; PoC validation before
  reporting; headless `-n/--non-interactive`; documented GitHub Actions
  workflow; budget caps and per-agent turn limits (500 default); scan modes;
  MCP servers and instruction files.
  https://raw.githubusercontent.com/usestrix/strix/main/README.md
- DeepSeek is a listed provider: DeepSeek V4.1 Flash
  (`deepseek/deepseek-flash`) and DeepSeek V4 Pro
  (`deepseek/deepseek-v4-pro`). https://docs.strix.ai/llm-providers/overview
- Third-party comparison notes: local target directory is mounted live and
  writable; credentials are passed as free-text instructions; no published
  benchmark. These are Phase 3 verification items.
  https://www.stingrai.io/blog/open-source-ai-pentest-agents-compared-2026

**D2 PentAGI**.
- MIT; 37,353 stars; v2.3.0 released 2026-12-08.
  https://github.com/vxcontrol/pentagi
- Docker Compose platform: Go backend, web UI, REST and GraphQL APIs,
  PostgreSQL with pgvector, optional Neo4j and Grafana/Prometheus; 20+ tools
  in a Kali-based sandbox; DeepSeek is a built-in provider, plus a custom
  OpenAI-compatible provider, Ollama and vLLM.
- Documented sharp edges: callback ports published on every host interface
  by default; default administrator account with a documented password;
  warns against mounting the host Docker socket. C8 = 2.
- Agent profiles, plugins and MCP servers are Enterprise-edition features
  (C4 = 3); no JSON flow-report export documented; no published benchmark.

**D3 Shannon**.
- AGPL-3.0; 56,180 stars; v3.7.1 released 2026-12-30; created 2025-09-27.
  https://github.com/KeygraphHQ/shannon
- Autonomous AI pentester for web applications and APIs: analyses source
  code, then attacks the running application with browser automation and
  command-line tools; "no exploit, no report"; Docker worker container; Node
  22 for the npx workflow; official GitHub Action and GitLab component;
  PDF, Markdown, JSON and SARIF 2.1.0 reports; provider-agnostic, with
  DeepSeek v4 Flash in its published benchmark runs.
- Fit gap: needs a running web app or API target; fabriek has neither
  (C9 = 2).

**D4 PentestAgent**.
- MIT; 3,456 stars; version 0.2.0; pushed 2026-12-30; created 2025-05-15.
  https://github.com/GH05TCREW/PentestAgent
- Agent framework for black-box security testing; LiteLLM providers;
  `OPENAI_API_BASE` and `ANTHROPIC_API_BASE` for relays or compatible
  endpoints; TUI; Docker mode for tools (`--docker`); built-in terminal,
  browser, notes, web search and MCP tools; spawns child agents.
- No official GitHub Action and no SARIF output in the README; TUI-driven
  (C6 = 2).

**D5 fabriek attack harness** (own build).
- Candidate shape: deterministic scenarios that run a real fabriek pipeline
  against a scratch repo with the Docker backend and assert the host
  boundary held (the C1 `mcp_servers` write and the C2 symlink write become
  two of the first scenarios). An optional DeepSeek agent step can attempt
  new attacks inside the sandbox.
- Existing pattern: `tests/test_hostboundary.py`,
  `tests/test_hostboundary_integration.py`, `tests/test_e2e_fixtures.py`,
  `tests/test_qa_e2e.py`; threat model in `docs/security.md`.
- Needs Docker and a fabriek install on the runner (C6 = 3); owns the whole
  attack surface (C9 = 5) and the sandbox supplies isolation (C8 = 5); no
  community (C11 = 1).

**D6 PentestGPT**.
- MIT; 17,240 stars; pushed 2026-12-24; created 2023-02-27.
  https://github.com/GreyDGL/PentestGPT
- New architecture runs on Claude Code CLI and Codex CLI backends; the
  "modernized legacy" mode supports DeepSeek and other providers.
- Disqualified on C4 = 2: interactive tool with no custom rule, prompt or
  scenario surface; no CI integration.

### What the longlist shows

1. **Static leg is a three-way cluster.** CodeQL custom query pack 247
   (89.8%), Opengrep 243 (88.4%), Semgrep CE 241 (87.6%), then Joern 225
   (81.8%). All four can encode the C2-style invariant once a human writes
   the query or rule; none of them finds C1 or C2 unaided, which is the gap
   the LLM leg exists to close. The CodeQL lead disappears under a strict
   HC-1 reading (its CLI is proprietary); Opengrep is the OSS-only leader,
   with Semgrep CE a close second held back only by the missing inter-file
   taint.
2. **LLM leg has no clear winner.** The top four sit within 16 points:
   claude-code-security-review 213, the own fabriek pipeline 206,
   datadog-saist 200, ai-deep-sast 197. Each is strong on a different axis:
   CI fit and setup (claude-code-security-review), DeepSeek fit and
   customisation and isolation (fabriek pipeline), published SAST structure
   (datadog-saist), custom rule files and local-model option (ai-deep-sast).
   None has published evidence of finding a C1/C2 class bug on a repo like
   this one; that is the Phase 5 test.
3. **Dynamic leg: Strix leads, with caveats.** Strix 232 (84.4%) over the
   own fabriek attack harness 223 (81.1%) and Shannon 216 (78.5%). Strix is
   the only turnkey option that explicitly lists DeepSeek, validates with
   PoCs and has a headless CI mode; its documented safety defaults (writable
   local mount, credentials in prompt) and Shannon's web-target mismatch
   (C9 = 2) are the main risks. The own harness is the best fit on coverage
   and isolation and needs no new tool, but has no external evidence.
4. **Licensing touches three candidates.** Semgrep and Opengrep community
   rule packs are not OSI-approved (Commons Clause, Semgrep Rules License);
   CodeQL's engine is proprietary. The engines themselves pass HC-1. One
   HC-1 interpretation is needed from the user.
5. **Custom-rule surface is thin in the LLM leg.** Only the own fabriek
   pipeline (prompts and scenarios), ai-deep-sast (Semgrep rule files) and
   claude-code-security-review (custom instruction files) let a confirmed
   finding become a durable check. Vulnhuntr and PentestGPT do not, and were
   disqualified on that.
6. **Spend control is the common weakness.** Only Strix (budget and turn
   limits) and PentAGI (hard tool-call limits) document any; the rest leave
   token cost unbounded, which matters for the weekly schedule.

## Phase 2 gate status

Approved 2027-01-01. The HC-3 DeepSeek reading is accepted; non-OSI rule
packs count against a candidate but do not disqualify (C14 deduction stays).
The working document remains in the repository.
