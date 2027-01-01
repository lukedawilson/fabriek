# Security assurance tooling selection: final results and recommendation

Date: 2027-01-01

This is the Phase 6 output for the eight Phase 5 candidates. Full integration
evidence is under `spikes/2027-01-01-security-assurance/`; the interactive
standalone report is `spikes/2027-01-01-security-assurance/report.html`.
The canonical selection record is
`planning-docs/2027-01-01-security-assurance-tooling-selection.md`.

## Recommendation

Adopt one primary component per leg, all starting advisory:

| Leg | Component | Score | Role |
| --- | --- | ---: | --- |
| Static | CodeQL custom query pack | 247 | Primary deterministic static layer in existing CI |
| Dynamic | fabriek attack harness | 223 | Scheduled and dispatch dynamic regression attacks against real fabriek runs |
| LLM exploration | datadog-saist v0.0.38 | 197 | Bounded weekly advisory pilot using DeepSeek |

No new leg blocks a pull request. CodeQL custom queries start advisory; stable
HIGH and CRITICAL deterministic rules may later block after a per-finding
commented dismissal workflow is in place. LLM and dynamic runs never block a
PR directly. Confirmed findings from either become deterministic CodeQL rules
or attack-harness regression tests.

### Why CodeQL custom queries

CodeQL custom queries scored highest (247) and reuse the CodeQL baseline
already present in CI. The custom pack detected the C1 production handoff at
`agents.py:156`, the complete `load_agent` to `create_mcp_tools` PoC flow, and
C2 at `sync_back.py:232`, with zero false positives on the supplied positive
and benign controls. It also stayed clean on the two known PR 107 assertion
false positives that the stock query suite flagged.

Measured cost is low in the existing workflow: database 9.46 s plus custom
analysis 8.26 s on the fixture; on PR 107, database 8.94 s, custom analysis
8.12 s, stock analysis 16.30 s. Queries and packs are MIT. The CodeQL CLI and
engine remain proprietary, but they are already part of the fixed baseline
with free use on public repositories; no new proprietary component is added.
The stock suite produced 203 results on PR 107, so the custom pack is the
targeted layer, not a replacement for triage of baseline alerts.

### Why the fabriek attack harness

The harness scored 223 and was the only dynamic candidate to complete a real
C1 and C2 attack against a Docker-backed fabriek run. Three real runs took
42.87 s wall time: C1 and C2 both changed their canary targets, and the benign
read-write control produced zero findings. It uses only two deterministic fake
LLM responses for the C1 scenario and zero paid model calls.

The harness proves the effect fabriek cares about in a disposable clone: a
declared-rw edit promoted by sync-back reaches the host boundary. It is an
in-house build with no independent adoption evidence, so the recommendation is
to run it on a schedule and dispatch, not on every PR and not as a blocking
check. Expand its scenarios to sandbox, egress, secret, pipeline, commit and
extension boundaries, with C1 and C2 retained as the first regression cases.

### Why datadog-saist for the LLM pilot

datadog-saist v0.0.38 is the Apache-2.0, DeepSeek-compatible LLM explorer with
an official release, SARIF output and a second-model verification stage. It
returned detections and DeepSeek confirmed/high verification for both C1 and
C2, with zero findings on the bounded benign control. The run took 16.244 s,
three forwarded calls and 16,208 tokens.

The limits are part of the recommendation: it scanned a 9,129-byte derived
bundle rather than the repository, and the prompt supplied validated SDK MCP
behaviour for C1. The three-call cap blocked location refinement and 18
further attempts, including 12 fallback-model requests; none reached another
provider. This is evidence for a bounded pilot, not a whole-repository
precision claim. Run it weekly with read-only source, a hard call cap, no
fallback provider, and no PR-blocking role.

The fabriek exploration pipeline scored 206 and found C2 at the original source
lines plus partial C1, but its run took 97.319 s, three DeepSeek calls and
45,556 tokens for guided source ranges. It produced no SARIF and no separate
output-token cap, and it is an unvalidated in-house build. Keep that spike as
an evaluation harness and prompt reference. Productize it only if the
datadog-saist pilot cannot express the threat model after real weekly runs.

## Final scores and decisions

The Phase 4 weighted scores remain the final scores; Phase 5 integration
evidence supports the same ordering rather than introducing a new weighting.
The recommendation combines those scores with the observed integration
results.

| Rank | Candidate | Score | Decision | Reason or condition |
| ---: | --- | ---: | --- | --- |
| 1 | CodeQL custom query pack | 247 | Adopt, advisory first | Highest score; reuses baseline; detects both with custom rules; $0 incremental tooling |
| 2 | Opengrep | 239 | Optional local companion | OSS, 0.84 s full-repository scan, detects both; keep out of the initial CI gate to avoid duplicate rule ownership |
| 3 | Joern | 225 | Keep on bench | Detects both via CPG query; JVM and query-authoring cost is not justified for the first cut |
| 4 | fabriek attack harness | 223 | Adopt, scheduled and dispatch | Only real dynamic C1/C2 success; 42.87 s; zero model cost; in-house evidence only |
| 5 | Strix | 211 | Defer | Two runs exhausted turns without C1/C2 assessment; needs isolated runner with SDK, Docker socket and proxy |
| 6 | fabriek exploration pipeline | 206 | Evaluation harness | Strong custom surface and isolation but guided partial C1, no SARIF or verification, higher tokens and time |
| 7 | Shannon | 199 | Defer | Mandatory reachable web/API target preflight blocked source analysis; fabriek has no running web target |
| 8 | datadog-saist | 197 | Adopt as weekly advisory pilot | DeepSeek-compatible, SARIF, model-verified both; bounded guided bundle; pilot limits and spend cap required |

## Cost projection

Tooling licence cost is $0 excluding LLM calls. CodeQL custom queries run in
the existing CodeQL workflow on existing GitHub Actions runners; the query pack
is MIT and the CLI is already licensed for the public repository. The attack
harness runs in Docker on `ubuntu-latest` or locally on macOS and makes no paid
model calls. datadog-saist adds only DeepSeek token spend for its bounded
weekly pilot.

| Item | Observed per run | Planned cadence | Projection and caveat |
| --- | --- | --- | --- |
| CodeQL custom pack | 8.26 s custom analysis; database 9.46 s on fixture (baseline database remains) | Existing CodeQL push, PR, weekly and dispatch | No new service fee; reuse existing database and runner |
| fabriek attack harness | 42.87 s for 3 real runs; 0 LLM tokens | Weekly schedule and manual dispatch | About 43 s of runner time; no LLM spend |
| datadog-saist pilot | 16.244 s; 16,208 tokens; 3 forwarded calls | Weekly advisory | 5 runs per month is about 81,040 tokens at observed scale; provider billing rate was unavailable, so set a hard call cap and confirm actual billing |
| fabriek exploration (not adopted now) | 97.319 s; 45,556 tokens; 3 calls | Evaluation only | 5 runs per month is about 227,780 tokens at observed scale |
| Strix (deferred) | 4,285,688 tokens across two runs; $0.10901262 estimated | None | Excluded from cost plan; no completed C1/C2 assessment |

The three recommended legs together add about 67 s of measured compute per
weekly cycle (8.26 s custom CodeQL analysis, 42.87 s harness, 16.244 s
datadog-saist), excluding existing CodeQL database generation and normal CI
overhead. The LLM pilot is bounded to 3 forwarded calls per weekly scan by
default; the observed monthly scale is about 81,040 tokens until actual
provider billing is recorded.

## Operating conditions

1. Keep all three legs advisory. No LLM or dynamic finding blocks a PR.
2. Promote a confirmed LLM or dynamic finding into a deterministic CodeQL
   query or attack-harness regression test. Only deterministic static checks
   may later block, and only after the dismissal workflow is documented.
3. Review the datadog-saist pilot after four weekly runs. Track precision,
   token spend, provider failures and whether it finds anything beyond the
   threat hypotheses supplied in the prompt.
4. Keep LLM source mounts read-only, send only approved public-source slices
   through the configured DeepSeek endpoint, enforce hard call and time caps,
   and keep credentials out of target reach.
5. Keep the dynamic harness on disposable clones with no host credentials,
   external time and turn caps, and the same egress limits used by fabriek.
6. Re-evaluate Strix only when it can run in an isolated runner with the SDK,
   Docker socket and proxy it requires. Revisit Shannon only if a web/API
   target exists that matches its required preflight.

## Evidence index

- Phase 5 test plan: `spikes/2027-01-01-security-assurance-test-plan.md`
- Consolidated results: `spikes/2027-01-01-security-assurance/README.md`
- Standalone HTML report: `spikes/2027-01-01-security-assurance/report.html`
- Ground truth: `spikes/2027-01-01-security-assurance/shared/README.md`
- Selection working document:
  `planning-docs/2027-01-01-security-assurance-tooling-selection.md`

Adoption remains pending user review of the Phase 5 packages and acceptance of
this advisory-first recommendation.
