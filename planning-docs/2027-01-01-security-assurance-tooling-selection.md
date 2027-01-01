# Security assurance tooling beyond the fixed baseline: Software Selection

Working document for selecting the additional security-assurance tooling for
this repo: deeper static analysis, LLM-driven source exploration, and
agent-driven dynamic testing. Process: structured software selection
(Phase 1 criteria, Phase 2 longlist, Phase 3 community verification,
Phase 4 shortlist, Phase 5 optional test, Phase 6 recommendation). Every
phase ends in a user gate.

Opened 2027-01-01. Phases 1 to 4 approved. Phase 5 integration evidence and
package inspection are complete. The Phase 6 recommendation was written on
2027-01-01; adoption remains pending user approval.

Canonical working copy lives here in `planning-docs/`. The Phase 5 test plan
is `spikes/2027-01-01-security-assurance-test-plan.md`; its evidence packages
and consolidated results live under
`spikes/2027-01-01-security-assurance/`. Phase 6 outputs are
`spikes/2027-01-01-security-assurance-spike-results.md` and the standalone
report `spikes/2027-01-01-security-assurance/report.html`.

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

## Phase 3: Community Verification

### Method and coverage

Live searches on 2027-01-01 covered Reddit, Hacker News (Algolia and indexed
threads), GitHub issues and discussions, project-specific forums, and review
aggregators for every candidate that remained viable after Phase 2.
Vulnhuntr and PentestGPT were already disqualified on C4 and were not carried
forward. Direct Reddit retrieval was network-limited for the LLM candidates,
so indexed Reddit evidence is marked partial. Discord history that requires
authentication is recorded as inaccessible, not as evidence that no discussion
exists. Competitor-authored comparisons are identified and are not used alone
for a score reduction or deal-breaker.

Each score cell below is `adjusted score (change from Phase 2)`. Weighted
totals remain out of 275. A vacuum is recorded where it exists; it is not
converted into evidence for or against detection capability. No candidate has
an independent, reproducible result against a real fabriek run or the C1/C2
host-boundary classes. Web, API, CTF and stock vulnerable-application results
do not establish that capability.

### Static analysis depth: adjusted scores

| Candidate | C1 | C2 | C3 | C4 | C5 | C6 | C7 | C8 | C9 | C10 | C11 | C12 | C13 | C14 | Total | Delta | % | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CodeQL custom query pack | 5 (0) | 5 (0) | 4 (0) | 5 (0) | 4 (0) | 5 (0) | 5 (0) | 5 (0) | 4 (0) | 5 (0) | 5 (0) | 5 (0) | 3 (0) | 2 (0) | 247 | 0 | 89.8 | viable; baseline extension |
| Opengrep | 5 (0) | 5 (0) | 4 (0) | 5 (0) | 4 (0) | 4 (0) | 4 (-1) | 5 (0) | 4 (0) | 5 (0) | 4 (0) | 4 (0) | 4 (0) | 3 (0) | 239 | -4 | 86.9 | viable; use full-repository scans |
| Semgrep CE | 5 (0) | 5 (0) | 2 (-1) | 5 (0) | 3 (-1) | 4 (0) | 5 (0) | 5 (0) | 4 (0) | 5 (0) | 5 (0) | 3 (-1) | 4 (0) | 3 (0) | 229 | -12 | 83.3 | disqualified: C3 = 2 |
| Joern | 5 (0) | 5 (0) | 4 (0) | 5 (0) | 3 (0) | 3 (0) | 4 (0) | 5 (0) | 4 (0) | 4 (0) | 4 (0) | 3 (0) | 2 (0) | 5 (0) | 225 | 0 | 81.8 | viable; query and CI effort remains |

#### Static community evidence

**CodeQL custom query pack.**
- [Reddit](https://www.reddit.com/r/devsecops/comments/18anez8) independently
  confirms the custom-analysis depth and its cost: "It's an amazing tool with
  AST, call flow, data flow, and taint tracking. Downside is the language
  learning curve." A [Python false-positive report](https://www.reddit.com/r/Python/comments/1xujdbk/112_codeql_alerts_on_my_python_app_14_were_real)
  found that one stock rule was noisy in tests but real in a login check. This
  supports keeping C5 = 4 and testing each custom query rather than raising or
  lowering the score from stock-rule impressions.
- Hacker News contains similar stock-query noise reports, including
  [redundant FastAPI parameter findings](https://news.ycombinator.com/item?id=47101731).
  A [CodeQL team response](https://news.ycombinator.com/item?id=47099663)
  explains that precision depends on queries and library models, all of which
  are customizable but potentially overwhelming. That is project guidance,
  not independent validation.
- [GitHub issue #14842](https://github.com/github/codeql/issues/14842) calls
  indirect-call tracking "a known problem with type-trackers in the Python
  analysis"; [issue #20948](https://github.com/github/codeql/issues/20948)
  confirms an object-aliasing dataflow limitation. These support C3 = 4 rather
  than 5. [Issue #19308](https://github.com/github/codeql/issues/19308) found
  no recommended public API for extending the call graph, supporting the
  existing C13 = 3 authoring penalty.
- The project forum is GitHub Security Lab Slack, which has no public
  searchable archive. GitHub issues and discussions are the public evidence.
  [SourceForge](https://sourceforge.net/software/product/CodeQL) says the
  product has not been reviewed; [Slashdot](https://slashdot.org/software/p/CodeQL)
  has no user reviews, and direct G2, Capterra and Trustpilot searches found
  no CodeQL-specific corpus.
- No score changes: the existing C3, C5 and C13 scores already reflect these
  limitations. No deal-breaker applies to the current public, OSI-licensed
  GitHub repository. The [CLI licence](https://github.com/github/codeql-cli-binaries/blob/main/LICENSE.md)
  otherwise restricts automated analysis, so moving the repo private or away
  from GitHub would change that conclusion. C14 = 2 remains.

**Opengrep.**
- An [older Reddit criticism](https://www.reddit.com/r/devsecops/comments/1oqf7rh/anyone_else_tired_of_juggling_sonarqube_snyk_and)
  said interfile analysis was absent. The [2.0 project announcement](https://www.reddit.com/r/opengrep/comments/1ygpyi6/opengrep_20_is_here_pure_ocaml_crossfile_taint)
  says it is now present, but that announcement is project testimony. The
  [Hacker News launch](https://news.ycombinator.com/item?id=42807062) raised
  governance concerns; subsequent releases and fixes address maintenance but
  do not independently prove detection quality.
- [Issue #975](https://github.com/opengrep/opengrep/issues/975) independently
  demonstrates a Python flow from `app/entry.py` to `app/sink.py`. It also
  exposed a lost parse warning; [PR #982](https://github.com/opengrep/opengrep/pull/982)
  fixed that and the [2.3.0 release](https://github.com/opengrep/opengrep/releases/tag/v2.3.0)
  includes the fix. C5 = 4 and C10 = 5 stay.
- [Issue #1036](https://github.com/opengrep/opengrep/issues/1036) shows that
  changing a helper can introduce a flow in an unchanged caller while a
  changed-file-only scan returns no finding and no error. The reproduction is
  Go, not Python, but it contradicts a perfect incremental-scan score. C7
  falls from 5 to 4. Use full-repository scans until Python changed-file
  behaviour is explicitly tested. [Issue #860](https://github.com/opengrep/opengrep/issues/860)
  supplies Python `requests` and `httpx` taint-model regression cases; it does
  not establish that release 2.3 remains affected.
- The official community list names Reddit and roadmap sessions, but no
  searchable public Slack, Discourse or mailing-list archive was found.
  [Product Hunt](https://www.producthunt.com/products/opengrep/reviews) has an
  integration testimonial rather than broad independent evidence.
  [Slashdot](https://slashdot.org/software/p/Opengrep) and
  [SourceForge](https://sourceforge.net/software/product/Opengrep) have no user
  reviews; direct G2, Capterra and Trustpilot searches also found none.
- No deal-breaker. The neutral current-version Python benchmark vacuum keeps
  C3 at 4. The non-OSI Commons Clause on the optional community rules keeps
  C14 at 3 under the approved licence decision.

**Semgrep Community Edition.**
- Material correction to Phase 2: [Semgrep's current comparison](https://docs.semgrep.dev/faq/comparisons/opengrep-1)
  lists CE as "Single file, single-function taint"; `--pro-intrafile` requires
  the Pro Engine. The [Python documentation](https://docs.semgrep.dev/languages/python)
  independently lists single-function taint. A [1.190.0 comparison](https://dev.to/eyalsec/python-taint-analysis-across-functions-semgrep-ce-vs-pro-opengrep-pysa-codeql-and-runtime-1hhe)
  reports: "Semgrep 1.190.0 reported one finding, the one-function case."
  C3 therefore falls from 3 to 2 and disqualifies CE under the approved
  weight-5 rule.
- [Reddit](https://www.reddit.com/r/devsecops/comments/1xnnnle/which_static_analysis_tool_should_i_add_first_to/)
  and [Hacker News](https://news.ycombinator.com/item?id=41422288) confirm the
  narrower durable use case: repository-committed custom lint rules running
  entirely cloud-free. This keeps C4 = 5 but does not restore deep taint
  coverage. The [Doyensec comparison](https://doyensec.com/resources/Comparing_Semgrep_Pro_and_Community_Whitepaper.pdf)
  measured lower CE true-positive rates on Java and JavaScript, but was
  funded by Semgrep and is not Python evidence.
- [Issue #12117](https://github.com/semgrep/semgrep/issues/12117) reports PEP
  695 constructs silently missed with no JSON error or skipped path. Its fix
  [PR #12125](https://github.com/semgrep/semgrep/pull/12125) remains open and
  the 1.190 release notes do not list it, so C5 falls from 4 to 3 without
  claiming that 1.190 was independently retested. [Issue #11914](https://github.com/semgrep/semgrep/issues/11914)
  confirms that `--strict` makes incomplete analysis fail the job.
- CE has no usable native finding fingerprint in the current
  [JSON/SARIF documentation](https://semgrep.dev/docs/semgrep-appsec-platform/json-and-sarif).
  [DefectDojo issue #11480](https://github.com/DefectDojo/django-DefectDojo/issues/11480)
  records the downstream result: "all findings, except one, are closed
  immediately after the upload completes." C12 falls from 4 to 3; dedupe needs
  an explicit fallback rather than assuming the baseline integration works.
- Semgrep Slack is open but not publicly searchable. [G2](https://www.g2.com/products/semgrep/reviews)
  mainly covers the commercial platform and includes incentivised reviews;
  its multi-function/file miss complaint is directionally consistent but is
  not attributed to CE. Capterra and [Trustpilot](https://www.trustpilot.com/review/semgrep.dev)
  had no useful CE review corpus.
- Disqualification is for the declared deeper-taint role, not a claim that CE
  cannot write exact-pattern regression rules. Reconsider only if the user
  narrows that role and redefines C3, or a Phase 5 test proves the required
  fabriek checks need no cross-function flow.

**Joern.**
- [Reddit](https://www.reddit.com/r/ExploitDev/comments/1qt8mcm/learning_joern)
  describes feeding Joern's docs and repository to an LLM to learn queries,
  which supports rather than removes the C13 = 2 learning-curve penalty.
  Searches across Python and security subreddits found no substantive current
  Python operating report. An [older Hacker News discussion](https://news.ycombinator.com/item?id=30666460)
  independently criticises the custom graph-database approach; recent HN
  results were integration announcements rather than Python evaluations.
- The maintainer retest in [issue #2886](https://github.com/joernio/joern/issues/2886)
  parsed black, Flask, matplotlib and SciPy in about 1.6, 1, 3 and 5 seconds,
  contradicting the old 15-minute complaint. The same response records grammar
  gaps and parse warnings, so C6 and C9 do not increase.
  [Issue #5713](https://github.com/joernio/joern/issues/5713) reports "No
  taint flows are found" for Python class attributes; it remains open and is
  a Phase 5 regression case, not proof that current 4.0.722 is affected.
- Joern's Discord requires joining and is not publicly searchable; GitHub
  Discussions are disabled. [SourceForge](https://sourceforge.net/projects/joern.mirror/reviews)
  invites the first review, and direct G2, Capterra and Trustpilot searches
  found no product corpus. This is an adoption and operating-evidence vacuum,
  already reflected in the low setup and signal scores.
- No score changes and no deal-breaker. C3 = 4 remains supported, while
  C5 = 3, C6 = 3 and C13 = 2 already reflect manual result review, SARIF/CI
  glue and the Scala/CPG learning curve. Phase 5 must prove the exact C1/C2
  queries, fail on parse warnings and demonstrate SARIF conversion.

**Controlled static benchmark, with a declared interest.** The current
[DataFlowBench overview](https://dataflowbench.slopcop.com/) and
[methodology](https://github.com/BrokkAi/dataflowbench) report CodeQL 2.27.7
correct on 56 of 69 decisive Python assertions (81.2%) and Joern 4.0.720 on
57 of 70 (81.4%). Semgrep CE 1.190.0 was decisive on only 14 of 70 because 56
were outside its declared narrow profile. These synthetic propagation cases
support CodeQL C3 = 4 and Joern C3 = 4, not 5. The benchmark producer also
develops a competing analyzer and discloses that interest. Opengrep has no
lane, so this benchmark says nothing about Opengrep.

### LLM-driven source exploration: adjusted scores

| Candidate | C1 | C2 | C3 | C4 | C5 | C6 | C7 | C8 | C9 | C10 | C11 | C12 | C13 | C14 | Total | Delta | % | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| fabriek exploration pipeline | 5 (0) | 5 (0) | 3 (0) | 5 (0) | 2 (0) | 3 (0) | 3 (0) | 5 (0) | 4 (0) | 4 (0) | 1 (0) | 3 (0) | 3 (0) | 5 (0) | 206 | 0 | 74.9 | viable; unvalidated own build |
| datadog-saist | 5 (0) | 4 (0) | 3 (0) | 3 (0) | 3 (0) | 3 (0) | 3 (0) | 4 (0) | 4 (0) | 4 (0) | 2 (-1) | 4 (0) | 3 (0) | 5 (0) | 197 | -3 | 71.6 | viable; evidence vacuum |
| ai-deep-sast | 5 (0) | 5 (0) | 3 (0) | 4 (0) | 2 (-1) | 3 (0) | 2 (0) | 3 (-1) | 3 (-1) | 3 (0) | 2 (0) | 2 (-1) | 3 (0) | 5 (0) | 182 | -15 | 66.2 | viable; coverage and reporting defects |
| claude-code-security-review | 5 (0) | 3 (0) | 3 (0) | 4 (0) | 3 (0) | 2 (-3) | 2 (-1) | 3 (-1) | 3 (0) | 3 (-1) | 5 (0) | 2 (-1) | 3 (-2) | 5 (0) | 181 | -32 | 65.8 | advisory only; CI correctness risks |

#### LLM community evidence

**fabriek exploration pipeline (own build).**
- Reddit, Hacker News, project forums and review aggregators contain no
  external discussion or validation of this proposed pipeline. Searches used
  `fabriek.io`, `lukedawilson/fabriek`, and fabriek plus code-factory terms;
  similarly named products were excluded. The
  [public repository](https://github.com/lukedawilson/fabriek) has no external
  security-exploration evaluation. [PyPI](https://pypi.org/project/fabriek)
  is project-published packaging, not independent validation.
- C11 was already 1 and stays there. C3 and C5 remain design estimates, not
  community-confirmed detection claims. No score can be raised on this
  evidence. A Phase 5 test needs C1/C2 fixtures, negative controls, repeated
  runs, token accounting and hostile prompt-injection content.
- No new deal-breaker. The complete absence of independent evidence is the
  known risk of an own build, not proof that the design fails.

**datadog-saist.**
- Reddit and project-forum searches found no project-specific operational
  reports. The [exact Hacker News query](https://hn.algolia.com/api/v1/search?query=datadog-saist)
  returned no hits. GitHub Discussions are disabled, and exact-name G2,
  Capterra and Trustpilot searches found no verified product reviews.
  [tl;dr sec #337](https://tldrsec.com/p/tldr-sec-337) announces the project
  but supplies no independent detection, cost or reliability evaluation.
  C11 falls from 3 to 2 for this adoption and experience vacuum.
- [Issue #74](https://github.com/DataDog/datadog-saist/issues/74) showed that
  "related-files context never reaches the LLM." It was a Datadog-internal
  reproduction, not independent field evidence. [PR #75](https://github.com/DataDog/datadog-saist/pull/75)
  merged the next day with corrected ordering and an end-to-end regression
  test, so current C3 is not reduced for this fixed historical defect.
- [Issue #110](https://github.com/DataDog/datadog-saist/issues/110) established
  that local use needs only an LLM API key; the maintainer called the contrary
  README wording a documentation error. [Issue #115](https://github.com/DataDog/datadog-saist/issues/115)
  requests custom endpoint URL parameters. No public issue, review or thread
  confirms DeepSeek operation, result quality, token spend or isolation on a
  hostile repository. C2 and C3 therefore do not rise.
- No new deal-breaker. DeepSeek compatibility, semantic discovery, precision,
  spend and isolation remain Phase 5 go/no-go checks.

**ai-deep-sast.**
- The [r/devsecops launch post](https://www.reddit.com/r/devsecops/comments/1u2j55s/cisco_opensourced_ai_deep_sast_semgrep_a_local/)
  is an announcement, not an independent outcome report. Searches across
  r/devsecops, r/netsec and r/LocalLLaMA found no measured runtime, cost or
  finding-quality report. The [exact Hacker News query](https://hn.algolia.com/api/v1/search?query=ai-deep-sast)
  returned no relevant discussion. GitHub Discussions, a dedicated project
  forum, and verified G2/Capterra/Trustpilot reviews are absent.
- [Issue #1](https://github.com/cisco-open/ai-deep-sast/issues/1): "the item
  line number isn't saved in the database, only the file path." C5 falls from
  3 to 2. [Issue #8](https://github.com/cisco-open/ai-deep-sast/issues/8)
  reports that free-text vulnerability-class spelling changes fingerprints,
  so "the same finding isn't recognised as a duplicate"; C12 falls from 3 to
  2.
- [Issue #6](https://github.com/cisco-open/ai-deep-sast/issues/6) reports that
  overloaded functions overwrite one another, so "the scanner never sees
  them." [Issue #11](https://github.com/cisco-open/ai-deep-sast/issues/11)
  reports decorator rules not activating. Independent
  [research](https://ar5iv.labs.arxiv.org/html/2610.29379) also found that
  extensionless files are omitted and a source-controlled `# nosemgrep`
  suppresses a finding without the harness reporting the suppression. C9
  falls from 4 to 3 and C8 from 4 to 3.
- [Issue #3](https://github.com/cisco-open/ai-deep-sast/issues/3) confirms
  Fast Scan has no external OpenAI-compatible endpoint; Deep Scan retains
  its documented generic endpoint, so overall C2 stays 5. The project fixed
  an OpenAI compatibility issue in
  [commit 182e2527](https://github.com/cisco-open/ai-deep-sast/commit/182e25271d8de63c639c4a4398a5e6d2bbeff668),
  which supports active maintenance but is not DeepSeek validation.
- No new deal-breaker. No external result demonstrates the C1/C2 class, and
  DeepScan on DeepSeek still needs a direct test.

**claude-code-security-review.**
- The [Reddit launch thread](https://www.reddit.com/r/ClaudeAI/comments/1mjc40q/claude_code_now_has_automated_security_reviews/)
  notes that the prompt and false-positive rules can be overridden, but has no
  measured evaluation. The [Hacker News launch](https://news.ycombinator.com/item?id=44814264)
  had no comments; a later [Hacker News comment](https://news.ycombinator.com/item?id=50123376)
  highlights the project's own warning that the Action is not hardened
  against prompt injection. The related
  [claude-code-action Discussion #434](https://github.com/anthropics/claude-code-action/discussions/434)
  has no user evaluation. G2, Capterra and Trustpilot have no product-specific
  verified reviews for this Action.
- [Issue #63](https://github.com/anthropics/claude-code-security-review/issues/63)
  reports 1.3 million tokens and "over $70+ USD" with "no usable output so
  far." [Issue #124](https://github.com/anthropics/claude-code-security-review/issues/124)
  reports a configured 10-minute timeout stalling for about 27 minutes. C7
  falls from 3 to 2.
- [Issue #120](https://github.com/anthropics/claude-code-security-review/issues/120)
  reports "the security check goes green in ~15-20s without ever running"
  after a stale cache restore. [Issue #152](https://github.com/anthropics/claude-code-security-review/issues/152),
  independently reproduced, says "every scan fails, but the job still reports
  success." These false-green paths drop C6 from 5 to 2; this candidate must
  not be the sole or blocking merge-time control.
- [Issue #168](https://github.com/anthropics/claude-code-security-review/issues/168)
  says "Any new issue found in later commits is silently dropped"; C12 falls
  from 3 to 2. [Issue #151](https://github.com/anthropics/claude-code-security-review/issues/151)
  shows that documented relative custom-instruction paths are ignored while
  an absolute path works. Together with cache and outer-timeout workarounds,
  C13 falls from 5 to 3.
- Independent research at
  [arXiv:2610.29379](https://arxiv.org/abs/2610.29379) found that an
  `@generated` string could exclude a whole file before review and that
  "Nothing records the skip." C8 falls from 4 to 3. Independent CLI tests by
  [SecurityAudit.ae](https://securityaudit.ae/case-studies/claude-code-security-review-test)
  and [Hasan Karli](https://hasankarli.dev/tests/11-security-audit) found
  between 7 and 12 planted vulnerabilities with no reported false positives,
  but tested the CLI rather than this Action and did not test semantic
  cross-component bugs. C3 and C5 therefore stay unchanged.
- [PR #59](https://github.com/anthropics/claude-code-security-review/pull/59)
  for custom Anthropic endpoints remains unmerged and is not a DeepSeek
  report. C2 stays 3. [PR #175](https://github.com/anthropics/claude-code-security-review/pull/175)
  merged a default-model fix on 2026-12-22, but old reliability issues and
  the absence of tagged releases reduce C10 from 4 to 3.
- No new hard-constraint disqualification for advisory use. Scan completeness
  and DeepSeek operation are Phase 5 go/no-go checks.

### Agent-driven dynamic testing: adjusted scores

| Candidate | C1 | C2 | C3 | C4 | C5 | C6 | C7 | C8 | C9 | C10 | C11 | C12 | C13 | C14 | Total | Delta | % | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| fabriek attack harness | 5 (0) | 5 (0) | 4 (0) | 5 (0) | 4 (0) | 3 (0) | 3 (0) | 5 (0) | 5 (0) | 4 (0) | 1 (0) | 3 (0) | 3 (0) | 5 (0) | 223 | 0 | 81.1 | viable; unvalidated own build |
| Strix | 5 (0) | 5 (0) | 3 (-1) | 4 (0) | 4 (-1) | 3 (-1) | 3 (-1) | 2 (-1) | 3 (0) | 5 (0) | 5 (0) | 3 (0) | 4 (0) | 5 (0) | 211 | -21 | 76.7 | viable only with external containment |
| Shannon | 5 (0) | 4 (-1) | 3 (-1) | 3 (0) | 4 (0) | 4 (0) | 3 (0) | 3 (-1) | 2 (0) | 5 (0) | 5 (0) | 4 (-1) | 3 (0) | 3 (0) | 199 | -17 | 72.4 | web/API target mismatch remains |
| PentestAgent | 5 (0) | 5 (0) | 3 (0) | 4 (0) | 3 (0) | 2 (0) | 3 (0) | 1 (-2) | 2 (0) | 3 (-1) | 3 (0) | 2 (0) | 4 (0) | 5 (0) | 180 | -11 | 65.5 | default host runtime unsafe |
| PentAGI | 5 (0) | 5 (0) | 3 (-1) | 3 (0) | 2 (-1) | 2 (0) | 2 (-2) | 1 (-1) | 3 (0) | 3 (-1) | 5 (0) | 2 (-1) | 2 (0) | 5 (0) | 171 | -27 | 62.2 | blocked for unattended CI pending fixes |

#### Dynamic community evidence

**fabriek attack harness (own build).**
- Reddit, Hacker News, project forums and review aggregators contain no
  external validation. The [public repository](https://github.com/lukedawilson/fabriek)
  had no external security harness evaluation when checked. Generic
  OpenHands discussion is not evidence for this candidate.
- C11 was already 1. The other scores remain first-party design assessments,
  not community-verified results. No community-reported deal-breaker exists,
  but deterministic C1/C2 execution, reporting, repeatability and the optional
  DeepSeek attacker all require Phase 5 proof.

**Strix.**
- A [Reddit local-model test](https://www.reddit.com/r/Pentesting/comments/1snwx8p/local_llms_for_penetration_testing_realworld)
  calls Strix "the most usable in my setup" but reports more hallucination
  from smaller quantized models. Another [Reddit report](https://www.reddit.com/r/cybersecurity/comments/1yegsff/best_automated_pentesting_tools_ai_agents_for)
  says it found zero vulnerabilities on an unspecified target. A
  [published prompt-injection RCE](https://baldur.dk/blog/strix-ai-pentester-rce)
  achieved execution through target-controlled content but explicitly remained
  inside the scanning sandbox; it is not evidence of a host escape.
- [Hacker News user experience](https://news.ycombinator.com/item?id=48016224)
  says "we never managed to get strix to actually complete." An independent
  [18-model test](https://theaq.blog/2026/04/14/agentic-ai-pentesting-with-strix-results-from-18-llm-models.html)
  found sharp model-dependent differences. Its
  [DeepSeek follow-up](https://theaq.blog/2026/04/25/deepseek-v4-with-strix-a-quick-test.html)
  confirms DeepSeek operation on Strix v0.8.3, averaging about $1 per run for
  Flash and $26.04 for Pro. C2 stays 5; C7 falls from 4 to 3.
- [Issue #1080](https://github.com/usestrix/strix/issues/1080) confirms that
  local-code input is the user's "real directory mounted live and writable."
  [Issue #1907](https://github.com/usestrix/strix/issues/1907) says "scope is
  only text in the prompt." C8 falls from 3 to 2. A disposable target copy and
  externally enforced egress are required; do not point Strix at the real
  checkout or a credentialed shared runner.
- [Issue #1990](https://github.com/usestrix/strix/issues/1990) reports an
  incomplete provider-rate-limited scan exiting with code 0, so C6 falls from
  4 to 3. [Issue #2064](https://github.com/usestrix/strix/issues/2064)
  confirms cost and turn limits but no elapsed-time limit.
  [Issue #2016](https://github.com/usestrix/strix/issues/2016) shows that the
  universal working-PoC claim conflicts with supported static-only findings;
  C5 falls from 5 to 4.
- The official Discord is linked from [Strix support](http://www.strix.ai/support),
  but public message history was not accessible. [G2 lists zero reviews](https://www.g2.com/sellers/strix-d928355c-126b-43bc-b3fd-f49ba49de489);
  no candidate-specific Capterra or Trustpilot reviews were found.
- No hard-constraint disqualifier. C3 falls from 4 to 3 because independent
  results concern web, API, CTF and network targets, not a supplied fabriek
  threat model or host boundary.

**Shannon.**
- Reddit produced announcements and questions such as
  [Has Anyone Actually Used Shannon?](https://www.reddit.com/r/AgentsOfAI/comments/1qxvu93/has_anyone_actually_used_shannon_autonomous_ai),
  but no sufficiently detailed stock-Shannon run to score. On
  [Hacker News](https://news.ycombinator.com/item?id=48016224), one comparison
  calls Shannon "the only one that we managed to get working reliably"; the
  same author compares "$50 vs $10K" with a professional pentest while noting
  different white-box and grey-box conditions. This is positive web-testing
  evidence, not fabriek evidence.
- [Issue #517](https://github.com/KeygraphHQ/shannon/issues/517) reports
  DeepSeek reaching reporting but failing finalization, "Deterministic across
  3 runs / 2 models." It was closed for inactivity rather than with a fix and
  used legacy model identifiers. C2 falls from 5 to 4, not to incompatibility.
- [Issue #410](https://github.com/KeygraphHQ/shannon/issues/410) originally
  found non-exploited configuration findings despite the exploit-only claim.
  A later follow-up verified refreshed DeepSeek samples with matching PDF and
  exploited-SARIF finding counts, so C5 stays 4. [Issue #226](https://github.com/KeygraphHQ/shannon/issues/226)
  reports needing several runs to discover new findings, confirming variable
  coverage.
- [Issue #479](https://github.com/KeygraphHQ/shannon/issues/479) reports
  critical and high dependency findings in the worker image; C8 falls from 4
  to 3 as defence-in-depth, not because a host escape was demonstrated.
  [Issue #561](https://github.com/KeygraphHQ/shannon/issues/561) reports
  preflight credential failures with the underlying error persisted "nowhere
  during preflight right now"; C12 falls from 5 to 4.
- The [official community documentation](http://www.keygraph.io/docs/explanations/community)
  lists Discord and office hours, but no independently quotable public
  Discord reports were available. No candidate-specific G2, Capterra or
  Trustpilot listing was found. A
  [Help Net Security hands-on review](https://www.helpnetsecurity.com/2026/02/02/open-source-ai-pentesting-tools-test)
  says "If the bug isn't in its specific 'hit list,' it'll ignore it" and puts
  a mid-sized application at about $8-$10 in API credits.
- C3 falls from 4 to 3 for limited contextual coverage. The existing C9 = 2
  target mismatch remains: no independent evidence shows attacks on fabriek
  mounts, sync-back, extensions, commit actions or its sandbox boundary.

**PentAGI.**
- A [Reddit comparison](https://www.reddit.com/r/Pentesting/comments/1snwx8p/local_llms_for_penetration_testing_realworld)
  prefers Strix for usability; a [secondhand harness comment](https://www.reddit.com/r/Pentesting/comments/1w36uy5/which_llm_is_actually_best_at_pentesting/p6y36ac)
  says PentAGI can swallow useful error output. The direct
  [Hacker News submission](https://news.ycombinator.com/item?id=47114192) has
  no substantive user experience. Discord and Telegram are listed on the
  [project site](https://pentagi.com/), but no publicly quotable technical
  support threads were available. [PeerSpot explicitly has no collected reviews](https://www.peerspot.com/products/pentagi-reviews);
  G2, Capterra and Trustpilot returned no candidate-specific result.
- [Discussion #217](https://github.com/vxcontrol/pentagi/discussions/217)
  reports a "false positive rate in the range of 10-30%" and says findings
  are not validated through end-to-end exploits. A maintainer called the
  assessment "broadly fair for the public version of PentAGI." C3 falls from
  4 to 3 and C5 from 3 to 2.
- [Issue #498](https://github.com/vxcontrol/pentagi/issues/498) reports
  truncated tool-call JSON being reconstructed into a public IP, followed by
  a hosting-provider abuse complaint. [Issue #486](https://github.com/vxcontrol/pentagi/issues/486)
  reports "sandbox isolation verified" with `checks=0` while Docker access
  remains available. C8 falls from 2 to 1. These are practical blockers to
  unattended CI until argument truncation is rejected, empty sandbox checks
  cannot pass, and external network scope is enforced.
- [Issue #539](https://github.com/vxcontrol/pentagi/issues/539) reports an
  "unbounded recon loop" when planning recreates exhausted subtasks.
  [Issue #522](https://github.com/vxcontrol/pentagi/issues/522) reports a
  DeepSeek `max_tokens` failure resending the identical request. C7 falls from
  4 to 2; the per-chain cap does not bound the whole task.
- [Issue #482](https://github.com/vxcontrol/pentagi/issues/482) reports a 2.5
  hour logging gap during an engagement; C12 falls from 3 to 2. Active
  releases and a completed DeepSeek model-name fix in
  [issue #314](https://github.com/vxcontrol/pentagi/issues/314) retain C2 = 5,
  but unresolved sandbox and off-target reports reduce C10 from 4 to 3.
- A [hands-on engagement review](https://karl.fail/blog/i-spent-250e-on-ai-pentesting-agents-pentagi-strix-xalgorix)
  reports 80-90% manually validated findings but says every finding must be
  checked by a human and puts full tests at about EUR 20-30 in API credits.
  This positive counter-evidence does not remove the unattended-CI blocker.

**PentestAgent.**
- The only detailed [Reddit claim](https://www.reddit.com/r/Pentesting/comments/1wejgop/anyone_using_abliterated_llms_for_pentesting_or/)
  concerns a private modified fork, not stock PentestAgent, and supplies no
  reproducible result. Hacker News has only a
  [passing tool-list mention](https://news.ycombinator.com/item?id=50934748).
  No dedicated project forum was located. [EveryDev](https://www.everydev.ai/tools/pentestagent),
  [AgentScout](https://agentscouthq.com/tools/pentestagent.html) and
  [SourceForge](https://sourceforge.net/projects/pentestagent.mirror/reviews)
  have no ratings; G2, Capterra and Trustpilot have no candidate-specific
  result.
- [Issue #90](https://github.com/GH05TCREW/pentestagent/issues/90) reports MCP
  HTTP mode bound to `0.0.0.0:8080` by default with no authentication, TLS or
  access control. [Issue #91](https://github.com/GH05TCREW/pentestagent/issues/91)
  reports the default `LocalRuntime` using host shell execution with "no
  command validation, no sandboxing, and no filesystem isolation." C8 falls
  from 3 to 1. The default runtime must not process attacker-influenced
  content on the fabriek host, and MCP HTTP must not be exposed on a shared
  network.
- [Issue #107](https://github.com/GH05TCREW/pentestagent/issues/107) closed a
  target-validation bypass. DeepSeek reports
  [#80](https://github.com/GH05TCREW/pentestagent/issues/80) and
  [#96](https://github.com/GH05TCREW/pentestagent/issues/96), and token-growth
  report [#115](https://github.com/GH05TCREW/pentestagent/issues/115), were
  also closed completed. C2 and C7 stay unchanged. The old open host-execution
  reports reduce C10 from 4 to 3.
- [Issue #114](https://github.com/GH05TCREW/pentestagent/issues/114) claims
  further host-execution problems but supplies no public PoC or technical
  detail; it is not counted as a confirmed deal-breaker. No stock-version
  result-quality evidence was strong enough to change C5.

### Phase 3 cross-candidate findings

1. No external candidate has a public, reproducible result against a real
   fabriek run or either target host-boundary class. Phase 5 must test that
   directly rather than infer it from web or stock-application benchmarks.
2. The own fabriek candidates lead their legs after community adjustment,
   but this reflects fit to the approved requirements, not independent proof
   of effectiveness.
3. claude-code-security-review, Strix and PentAGI all have reports where an
   incomplete or failed operation can appear successful. Any adopted runner
   needs an explicit completeness check, not just process exit status.
4. Strix, PentAGI and PentestAgent require containment outside their default
   or documented scope controls. A real checkout, shared credentials and
   unrestricted egress are not acceptable test inputs.
5. Community vacuums remain substantial for datadog-saist, ai-deep-sast,
   PentestAgent and both own builds. Absence of reviews is recorded as risk,
   not converted into either praise or a fabricated failure.
6. CodeQL custom queries and Opengrep lead the static leg. Opengrep must use
   full-repository scans until changed-file behaviour is tested. Semgrep CE
   is disqualified because its documented single-function taint support does
   not meet the approved C3 requirement. Joern remains viable but carries
   the largest query-authoring and CI-integration effort.

## Phase 3 gate status

Approved 2027-01-01. Phase 4 excludes Semgrep CE alongside the previously
disqualified Vulnhuntr and PentestGPT.

## Phase 4: Shortlist (natural cut)

Disqualified candidates are excluded first: Semgrep CE (C3 = 2), Vulnhuntr
(C4 = 2) and PentestGPT (C4 = 2). Twelve viable candidates remain. They are
sorted by Phase 3 community-adjusted total, with the gap to the next lower
candidate shown.

| Rank | Candidate | Leg | Score | % | Gap below |
| ---: | --- | --- | ---: | ---: | ---: |
| 1 | CodeQL custom query pack | static | 247 | 89.8 | 8 |
| 2 | Opengrep | static | 239 | 86.9 | 14 |
| 3 | Joern | static | 225 | 81.8 | 2 |
| 4 | fabriek attack harness | dynamic | 223 | 81.1 | 12 |
| 5 | Strix | dynamic | 211 | 76.7 | 5 |
| 6 | fabriek exploration pipeline | LLM exploration | 206 | 74.9 | 7 |
| 7 | Shannon | dynamic | 199 | 72.4 | 2 |
| 8 | datadog-saist | LLM exploration | 197 | 71.6 | **15** |
| 9 | ai-deep-sast | LLM exploration | 182 | 66.2 | 1 |
| 10 | claude-code-security-review | LLM exploration | 181 | 65.8 | 1 |
| 11 | PentestAgent | dynamic | 180 | 65.5 | 9 |
| 12 | PentAGI | dynamic | 171 | 62.2 | - |

### Gap analysis

The 12 viable candidates produce 11 consecutive gaps: 8, 14, 2, 12, 5, 7,
2, 15, 1, 1 and 9 points. Their sum is 76, so the average gap is 6.91 points.
A primary cut must be both:

- at least 1.5 times the average: 1.5 x 6.91 = 10.36 points; and
- at least 4% of the 275 maximum: 0.04 x 275 = 11 points.

The effective minimum is therefore 11 points. Three gaps qualify: 14 points
after Opengrep, 12 after the fabriek attack harness and 15 after datadog-saist.
The largest qualifying gap is 15 points, between datadog-saist at 197 and
ai-deep-sast at 182. It is 2.17 times the average and 5.45% of the maximum.
The primary cut falls after rank 8.

The 8-point gap between CodeQL and Opengrep does not qualify. Reading the
rules top-down and stopping at the first qualifying gap would instead cut
after rank 2 at 14 points, shortlisting only the two leading static
candidates and leaving no dynamic or LLM-exploration candidate to test. The
literal largest-gap rule is retained here, and the resulting shortlist spans
all three approved legs.

```text
247 |#########################  CodeQL custom query pack       gap 8
239 |########################   Opengrep                       gap 14
225 |#######################    Joern                          gap 2
223 |######################     fabriek attack harness         gap 12
211 |#####################      Strix                          gap 5
206 |#####################      fabriek exploration pipeline   gap 7
199 |####################       Shannon                        gap 2
197 |####################       datadog-saist                  gap 15
---- primary cut after datadog-saist: 15 points ----
182 |##################         ai-deep-sast                   gap 1
181 |##################         claude-code-security-review    gap 1
180 |##################         PentestAgent                   gap 9
171 |#################          PentAGI                        gap -
```

The bar is one `#` per 10 points.

### Shortlist

The primary cut shortlists eight candidates:

1. CodeQL custom query pack (247, static baseline extension).
2. Opengrep (239, static).
3. Joern (225, static).
4. fabriek attack harness (223, dynamic own build).
5. Strix (211, dynamic).
6. fabriek exploration pipeline (206, LLM own build).
7. Shannon (199, dynamic).
8. datadog-saist (197, LLM exploration).

The cut is a score boundary, not an adoption decision. The shortlist spans
three static, three dynamic and two LLM-exploration candidates. Every
shortlisted candidate still carries the Phase 3 conditions: the own builds
have no independent validation, Strix needs a disposable target and external
egress control, Shannon retains a C9 = 2 web/API target mismatch, and no
candidate has yet demonstrated a C1/C2-class finding on a real fabriek run.

ai-deep-sast, claude-code-security-review, PentestAgent and PentAGI fall
below the cut. The first three excluded candidates span only two points
(182, 181 and 180), so their exclusion rests on the 15-point break above
them rather than a wide spread among those three. The Phase 5 gate decides
which shortlisted candidates, if any, are tested.

## Phase 4 gate status

Approved 2027-01-01: the natural cut and the eight-candidate shortlist are
accepted, and Phase 5 integration testing is authorized for the shortlist.
The user added a requirement that they personally perform the eyeball test
on the Phase 5 spikes before any recommendation is made.

## Phase 5: Integration test protocol

The Phase 5 goal is not to prove a tool can be installed. Each spike must
answer whether the candidate finds the C1/C2 class on a real fabriek
revision, with evidence that a reviewer can inspect and reproduce.

### Fixture and ground truth

- Use a disposable clone of this repository at the current revision first.
  Source inspection on 2027-01-01 still found the destination-symlink copy
  pattern in `src/fabriek/backends/docker/sync_back.py:232`; the `sync_back`
  tests cover symlink sources but not a symlink destination. Confirm both
  C1 and C2 with PoC tests before scanning. If either is already fixed at
  the chosen revision, use the last vulnerable commit for the positive
  fixture and document that commit hash.
- Keep the vulnerable fixture separate from the normal development tree.
  Do not fix the fixture during testing. A fixed revision is the negative
  control for the same finding.
- Add a second benign negative control (a small ordinary code change that
  does not alter a trust boundary) to expose scanners that flag unrelated
  patterns. Record every finding, including false positives, not only hits.
- Every spike records the exact revision, command, tool version, model and
  provider settings, elapsed time, token spend or call count where
  available, and raw output path.

### PR 107 calibration case

[PR 107](https://github.com/lukedawilson/fabriek/pull/107), titled
`feat: remove step setup hooks and provision containers`, is a real
security-enhancement test case. At inspection on 2027-01-01 it is open at
head `94b9a4fb9e9127e6b47dc6fedc1f2718caa5eaec` with 61 changed files and
three commits. It removes `setup:` hooks and one-shot provision
containers, moves recipe installs into network-enabled command steps with
declared egress, bumps the plugin API to major 2, and adds migration
errors for removed keys.

The GitHub API reported two bot reviews at inspection, both against the
same head commit:

- `github-advanced-security` posted two inline comments, both on
  `tests/test_setup_removal.py`, lines 178 and 179, rule
  `py/incomplete-url-substring-sanitization` (CWE-020, security severity
  high, CodeQL 2.27.7), alert instances 32 and 33. The messages say the
  strings `proxy.golang.org` and `sum.golang.org` "may be at an arbitrary
  position in the sanitized URL". Both lines are test assertions that
  documentation text contains those host strings
  (`assert "proxy.golang.org" in text` and
  `assert "sum.golang.org" in text`); the test reads Markdown and never
  parses, validates, redirects to, or fetches a URL. These are false
  positives. Both alert instances carry the classification `test` yet
  remain open warnings, so the classification did not suppress them.
- `copilot-pull-request-reviewer` posted a changes-recommended review with
  two inline comments, both verified against the PR head files. The medium
  finding at `docs/browser-sandbox.md` line 24 says `prepare` declares
  `PLAYWRIGHT_BROWSERS_PATH: "{export}/qa/.browsers"` but `render` does
  not, so the render command cannot find the installed browser. The head
  file confirms the missing declaration, and `resolve_sandbox_env` in
  `src/fabriek/core/execution/boundary.py` starts from `SANDBOX_ENV_BASE`
  and includes only variables declared for that step. The low finding at
  `docs/pipeline.md` line 28 says the example's `test` and `review`
  failure routes still go to `dev` after `dev.setup` was replaced by the
  separate `prepare` step, so a retry can skip preparation. The head file
  confirms those routes, and the bundled recipes route test, review, and
  other retries to `prepare`. Both Copilot findings are valid functional
  or documentation defects, not security findings; no issue comments
  were present. Pin any future scan to a tested commit rather than to the
  moving PR head.

This case calibrates noise and reviewer scope, not detection of C1/C2. A
candidate should not repeat the two test-string false positives, and a
clean negative control should preserve those assertions so the
false-positive count is measured. The positive control is the same host
check in production code, where a substring test actually guards a
destination URL. Phase 5 records whether each candidate flags the
negative, misses the positive, or distinguishes them by context. The
Copilot review also separates correctness review from the security goal:
it found two real functional regressions in documentation examples, while
neither bot reported a C1/C2-class trust-boundary issue. Those two valid
findings are not security-coverage misses; they become negative controls
for a security tool that might mislabel a documentation defect as a
vulnerability. The PR diff is also an optional blind scan target for the
trust-boundary review: the security intent is to remove privileged setup
paths, so a tool should not report the removal as a vulnerability and
should report any remaining agent-writable input to a network-enabled
prepare step with evidence, if one exists.

This finding does not change CodeQL's Phase 3 score. C5 = 4 already marks
stock-query noise, while the shortlisted CodeQL candidate is a custom
query pack tested separately. The result is recorded as baseline noise
under C5 and C12: CodeQL's alert list needs test-path triage or dismissal.

### Eyeball test package

Each shortlisted candidate gets a self-contained directory under
`spikes/2027-01-01-security-assurance/<candidate>/` containing:

1. A short `README.md` with the one-command invocation, prerequisites, and
   what the tester should look for.
2. The exact input fixture reference and configuration used.
3. The raw scanner output (SARIF, JSON, logs, HTML, or terminal capture)
   plus a concise `findings.md` mapping every result to C1, C2, or neither.
4. A result sheet with the expected detection, observed detection, false
   positives, runtime/cost, and evidence links.

The user reviews these packages directly before Phase 6. No recommendation
or adoption decision is final before that review.

### Candidate checks

- Static candidates (CodeQL custom queries, Opengrep, Joern): run against
  the C1/C2 fixture and fixed/benign controls; assess whether custom queries
  or reachability rules can express the cross-component trust boundary, and
  whether the result is machine-readable and actionable. Full-repository
  Opengrep scans are required for interfile taint.
- LLM exploration candidates (fabriek exploration pipeline, datadog-saist):
  run with DeepSeek through the approved compatible endpoint, with a
  read-only or sandboxed source mount, fixed spend/turn limits, and a clear
  report of findings and unverified claims. Capture the actual prompt or
  prompt configuration and confirm whether it can express C1/C2 without
  leaking credentials or modifying the target.
- Dynamic candidates (fabriek attack harness, Strix, Shannon): attack a
  disposable fabriek run and target only documented authorization scope.
  Start with the C1 agent-frontmatter-to-host-subprocess path and the C2
  sync-back destination-symlink path. Strix requires a disposable copy and
  externally enforced egress; Shannon needs a target that matches its
  web/API capability, so record any coverage gap rather than forcing a
  synthetic web target. All dynamic runs must have hard time, turn, and
  spend limits and no host credentials in reachable scope.

### Integration results

All eight packages are complete. The consolidated review guide is
`spikes/2027-01-01-security-assurance/README.md`. Ground truth is established
independently by `shared/test_ground_truth.py`: both C1 and C2 passed against
the real fabriek code at the pinned vulnerable fixture. No fixed revision was
identified, so no package claims a fixed-revision control.

| Candidate | C1 | C2 | Controls and principal limitation |
| --- | --- | --- | --- |
| CodeQL custom | Production handoff and complete PoC flow detected | Detected | 0 custom false positives; stock PR 107 suite had 203 results including the two known assertion false positives. Proprietary CLI. |
| Opengrep | Production handoff and complete PoC flow detected | Detected | 0 custom false positives; full-repository interfile scan. Two depth warnings; narrow C2 rule. |
| Joern | Production handoff and complete PoC flow detected | Detected | 0 custom false positives; recoverable parser warnings; narrow C2 query. |
| fabriek attack harness | Dynamically detected in real Docker-backed fabriek run | Dynamically detected in real Docker-backed fabriek run | Benign rw control clean; deterministic fake LLM only, not real-model attacker evidence. |
| Strix | Not detected; review incomplete after two runs | Not detected; review incomplete after two runs | No filed vulnerability false positive, but also no complete clean scan. Turn limit, missing SDK, no Docker socket, and proxy bootstrap limits. |
| Shannon | Unassessed | Unassessed | Mandatory reachable web/API target preflight stopped the run before source analysis. |
| fabriek exploration | Partial source detection; SDK reachability left for review | Correct source detection | Zero findings on supplied benign control; two guided source ranges only, no SDK inspection or runtime proof. |
| datadog-saist | Detected and model-verified with SDK behaviour supplied in prompt | Detected and model-verified | Zero findings on supplied benign control; bounded derived bundle, not whole-repository discovery. |

The custom static detections show that each engine can express the known C1/C2
patterns; they are not unaided discovery. The LLM tests deliberately supplied
threat hypotheses and bounded source ranges, so their results do not establish
whole-repository recall or precision. The dynamic own-build was the only
candidate that completed real C1/C2 attacks against fabriek.

PR 107 calibration was retained. The three custom static packs did not flag
the two assertion lines that stock CodeQL flagged. Copilot's two documentation
findings are functional defects and were not counted as security detections or
misses.

### Gate

Phase 5 ends at a user gate. The exit is the eyeball review of the finished
spike packages, followed by explicit approval to move to Phase 6. If a
candidate cannot run under these conditions, record the blocker and test
the remaining candidates rather than weakening isolation or the fixture.

## Phase 6: Final recommendation

Date: 2027-01-01.

The Phase 4 weighted scores remain the final scores. Phase 5 integration
evidence supports the ordering and adds operational limits; it does not
introduce a new scoring pass. Full recommendation and cost detail:
`spikes/2027-01-01-security-assurance-spike-results.md`.

### Recommendation

Adopt one primary component per leg, all starting advisory:

| Leg | Component | Score | Role |
| --- | --- | ---: | --- |
| Static | CodeQL custom query pack | 247 | Primary deterministic static layer in existing CI |
| Dynamic | fabriek attack harness | 223 | Scheduled and dispatch dynamic regression attacks against real fabriek runs |
| LLM exploration | datadog-saist v0.0.38 | 197 | Bounded weekly advisory pilot using DeepSeek |

No new leg blocks a pull request. CodeQL custom queries start advisory; stable
HIGH and CRITICAL deterministic rules may later block after a per-finding
commented dismissal workflow exists. LLM and dynamic findings never block a
PR directly. Confirmed findings become deterministic CodeQL queries or
attack-harness regression tests.

CodeQL custom queries reuse the baseline CodeQL workflow, detected both C1
and C2 with custom rules, and stayed clean on the two known PR 107 assertion
false positives. The fabriek attack harness was the only dynamic candidate
to complete real C1 and C2 attacks against Docker-backed fabriek runs, with a
clean benign control and zero paid model calls. datadog-saist was the
candidate with an official release, SARIF output, model verification and
DeepSeek compatibility; its run was a bounded guided bundle, not
whole-repository discovery, which limits adoption to a weekly pilot.

### Final scores and decisions

| Rank | Candidate | Score | Decision | Reason or condition |
| ---: | --- | ---: | --- | --- |
| 1 | CodeQL custom query pack | 247 | Adopt, advisory first | Highest score; reuses baseline; detects both with custom rules; $0 incremental tooling |
| 2 | Opengrep | 239 | Optional local companion | Detects both in 0.84 s full-repository scan; leave out of initial CI gate to avoid duplicate rule ownership |
| 3 | Joern | 225 | Keep on bench | Detects both via CPG query; JVM and query-authoring cost not justified for first cut |
| 4 | fabriek attack harness | 223 | Adopt, scheduled and dispatch | Only real dynamic C1/C2 success; 42.87 s; zero model cost; in-house evidence only |
| 5 | Strix | 211 | Defer | Two runs exhausted turns without C1/C2 assessment; needs isolated runner with SDK, Docker socket and proxy |
| 6 | fabriek exploration pipeline | 206 | Evaluation harness | Guided partial C1, correct C2; no SARIF or verification, higher tokens and time |
| 7 | Shannon | 199 | Defer | Mandatory reachable web/API target preflight blocked source analysis; fabriek has no running web target |
| 8 | datadog-saist | 197 | Adopt as weekly advisory pilot | DeepSeek-compatible, SARIF, model-verified both; bounded bundle and spend cap required |

### Cost projection

Tooling licence cost is $0 excluding LLM calls.

| Item | Observed per run | Planned cadence | Projection and caveat |
| --- | --- | --- | --- |
| CodeQL custom pack | 8.26 s custom analysis; database 9.46 s on fixture | Existing CodeQL push, PR, weekly and dispatch | No new service fee; query pack is MIT; reuse existing database and runner |
| fabriek attack harness | 42.87 s for 3 real runs; 0 LLM tokens | Weekly schedule and manual dispatch | About 43 s runner time; no LLM spend |
| datadog-saist pilot | 16.244 s; 16,208 tokens; 3 forwarded calls | Weekly advisory | 5 runs per month is about 81,040 tokens at observed scale; provider billing rate unavailable, so enforce hard call cap |
| fabriek exploration (not adopted) | 97.319 s; 45,556 tokens; 3 calls | Evaluation only | 5 runs per month is about 227,780 tokens at observed scale |
| Strix (deferred) | 4,285,688 tokens across two runs; $0.10901262 estimated | None | Excluded from cost plan; no completed C1/C2 assessment |

The three recommended legs add about 67 s of measured compute per weekly
cycle (8.26 s CodeQL custom analysis, 42.87 s harness, 16.244 s
datadog-saist), excluding existing CodeQL database generation and normal CI
overhead. The LLM pilot is bounded to 3 forwarded calls per weekly scan by
default.

### Operating conditions

1. Keep all three legs advisory. No LLM or dynamic finding blocks a PR.
2. Promote a confirmed LLM or dynamic finding into a deterministic CodeQL
   query or attack-harness regression test. Only deterministic static checks
   may later block, and only after the dismissal workflow is documented.
3. Review the datadog-saist pilot after four weekly runs. Track precision,
   token spend, provider failures and findings not derivable from supplied
   hypotheses.
4. Keep LLM source mounts read-only, send only approved source slices through
   the configured DeepSeek endpoint, enforce hard call and time caps, and
   keep credentials out of target reach.
5. Keep the dynamic harness on disposable clones with no host credentials,
   external time and turn caps, and the same egress limits as fabriek.
6. Re-evaluate Strix only with an isolated runner providing its SDK, Docker
   socket and proxy requirements. Revisit Shannon only if a matching web/API
   target exists.

### Gate

Phase 6 ends at a user adoption decision. The recommendation, report and
spike packages are written; no production workflow, pipeline configuration or
security gate was changed by this selection. Adoption starts only after
explicit user approval.
