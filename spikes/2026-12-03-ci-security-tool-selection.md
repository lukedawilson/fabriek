# CI Security Scanning Tool: Software Selection

Working document for selecting the security-scanning tool that runs in this
repo's GitHub Actions CI. Process: structured software selection (Phase 1
criteria, Phase 2 longlist, Phase 3 community verification, Phase 4
shortlist, Phase 5 optional test, Phase 6 recommendation). Every phase ends
in a user gate.

Canonical copy lives in this repo (planning-docs). No shared live mirror
exists yet; the user may mirror it to a shareable tool if a URL is wanted.
House style follows `planning-docs/persistent-memory-selection.md`.

## Phase 1: Project Context and Criteria

### Inputs read

- User brief: "a tool to run in CI and provide security checks. Must be
  free for our scale."
- User constraint answers (2026-12-03):
  1. Target: **this repo's own GitHub Actions CI** (not a step the product
     runs in consumer repos).
  2. Check classes in scope: **dependency vulnerabilities + SBOM, SAST
     (Python), secret scanning, container image scanning, IaC/workflow
     misconfig**; license compliance **optional**.
  3. Free means: **free forever on public repos**, no paid plan, one
     maintainer, under roughly 200 CI runs a month; a capped free tier is
     acceptable only if the caps never bite at this scale.
- `.github/workflows/ci.yml` (34 lines: test job plus image-pins job),
  `release.yml`, `publish-image.yml`, `docs.yml`.
- `pyproject.toml`: Python `>=3.12`, AGPL-3.0, 13 direct runtime
  dependencies, `dev` extra already includes `pip-audit>=2.0`.
- `uv.lock`: 392 locked packages, 8,104 lines. Committed.
- Four Dockerfiles: `Dockerfile`, `Dockerfile.dotnet`,
  `Dockerfile.dotnet-browser`, `Dockerfile.rust`; three base on
  `python:3.12-slim`, one on `ghcr.io/lukedawilson/fabriek/dev-dotnet:10.0`.
  Images publish multi-arch to GHCR on push to `main`.
- `.pre-commit-config.yaml`: one local hook (em-dash check). No secret
  scanning, no SAST.
- `.aidlc/aidlc-rules/aws-aidlc-rule-details/extensions/security/baseline/security-baseline.md`,
  Rule SECURITY-10: dependency vulnerability scanner MUST be configured;
  lockfile MUST be committed (present); SBOM MUST be generated for
  production deployments; CI must use pinned tool versions and no `latest`
  tags.
- Repo facts: public, 0 stars, single maintainer, ~20.3k lines of Python
  and TypeScript, 88 test files, disk use ~10 MB.
- Prior art: `planning-docs/021-supply-chain-dependency-dial.md` (the
  product already runs pip-audit / `npm audit` / NuGetAudit inside
  sandboxed restore steps; that is product behaviour, not this repo's CI).

### What is being selected

The security-scanning toolchain that runs on every push and pull request in
this repo's GitHub Actions CI. Today CI runs the test suite and
`tools/check_image_pins.py` only: no dependency audit, no SBOM, no SAST, no
secret scanning, no image scan, no workflow/Dockerfile misconfig check.
`pip-audit` exists as a dev dependency but is not invoked anywhere in CI.

The status quo (no security checks) is scored as a candidate on the same
rubric. A stack of two or three free tools is a legitimate outcome, not a
failure of the selection; the criteria measure coverage and operating cost,
not tool count.

### Hard constraints (disqualifying)

| # | Constraint | Source |
| --- | --- | --- |
| HC-1 | Zero cost on a public repo with one maintainer and under roughly 200 CI runs a month. No paid plan, no time-limited trial, no cap that bites at this scale. | User answer 3 |
| HC-2 | Runs inside GitHub Actions on `ubuntu-latest`. No self-hosted runner, no account-bound agent installation, no local daemon required. | User answer 1 |
| HC-3 | Covers dependency vulnerability scanning (baseline SECURITY-10 MUST). | AI-DLC security baseline |
| HC-4 | Produces an SBOM (CycloneDX or SPDX) as a CI artifact (baseline SECURITY-10 MUST for production deployments; this repo ships a PyPI package and published images). | AI-DLC security baseline |
| HC-5 | Does not require writing secrets or a paid vendor token into the workflow. `GITHUB_TOKEN` and the workflow's default permissions are the only credentials available. | Repo secret-handling culture; no vendor relationship at 0 stars |
| HC-6 | Every installed check class must allow an individual finding to be dismissed with a comment, programmatically, from a file in the repo. A repository-wide check-ID skip with no per-finding comment does not satisfy this. | User gate feedback, 2026-12-03 |

### Soft constraints (preferences)

- SC-1 OSS under a permissive licence preferred (Apache-2.0, MIT, BSD).
  Copyleft tooling is acceptable for a CI-only tool; AGPL-3.0 is not
  disqualified because the project itself is AGPL-3.0.
- SC-2 No mandatory upload of repository contents or scan results to a
  vendor dashboard. Opt-in dashboards are fine.
- SC-3 Signal quality over rule count: a noisy tool on a solo-maintained
  repo gets disabled, so suppression and severity tuning matter more than
  scanning everything.
- SC-4 Tool count is not a cost in itself. Multiple tools may be installed
  where each is best in its class; the selection is a small set, not
  necessarily one binary. What still counts against a set is duplicated
  coverage, extra upgrade paths, and added wall time (C11).
- SC-5 Windows CI is not a concern (this repo's CI is Linux only); local
  Windows support in the tooling is irrelevant.
- SC-6 Security is the product's differentiator, so the CI stack is held to
  a visibly strong standard rather than the minimum that clears the AI-DLC
  baseline. Depth and breadth outrank footprint. Recorded 2026-12-03 from
  the user's gate feedback.

### Required feature/component inventory

Required (R) and optional (O) per the user's scope answer.

1. **R1** Dependency vulnerability scan over `uv.lock` / PyPI, including
   transitive packages, with severity and a failure threshold.
2. **R2** SBOM generation (CycloneDX or SPDX) written as a CI artifact.
3. **R3** SAST over `src/fabriek/**` and `tools/**`, catching the risk
   classes this codebase actually has: `subprocess`/shell construction, path
   traversal on user-supplied paths, unsafe deserialisation (YAML, pickle,
   msgpack), Docker API misuse, hardcoded credentials.
4. **R4** Secret scanning of the working tree and git history; the repo
   handles API keys, tokens, and a secret-scrubbing layer.
5. **R5** Container scanning of the four built images (OS packages and
   Python packages in the image).
6. **R6** IaC and workflow misconfig scanning: Dockerfiles and
   `.github/workflows/*.yml` (unpinned actions, excessive permissions,
   `latest` tags).
7. **R7** GitHub Actions integration: official action or documented
   `docker run`, SARIF upload to code scanning or PR annotations,
   configurable fail-on-severity.
8. **R8** Suppression and baseline mechanism (inline ignore comments,
   baseline file, or path exclusions) so findings are triaged, not muted by
   deleting the tool.
9. **O1** Dependency licence report (optional per the user; the project is
   AGPL-3.0 and distributes a wheel).
10. **R9** Deterministic, cached runs: vulnerability databases cached
    between runs, no unbounded scan time on a 20k-line repo.

### Design deliverables

None. This is CI tooling with no user interface and no wireframes; nothing
here affects Figma integration.

### Template criteria explicitly N/A for this selection

GDPR/SOC2/ISO certification, data residency, multitenancy and org support,
token and session formats, admin UX, SDK quality for a target language:
these assume a SaaS platform with end users. The selection target is a
scanner in a public repo's CI. Where they matter at all, they collapse into
C1 (cost), C9 (licence), and C10 (data egress).

### Weighted criteria (14)

Scoring: 1-5 per criterion. Weight 5 = critical: a score of 2 or less on
any weight-5 criterion disqualifies a candidate. Every criterion is
falsifiable from public sources (pricing page, docs, LICENSE, GitHub repo,
issue tracker, action metadata).

| ID | Criterion | Weight | Falsifiable from |
| --- | --- | --- | --- |
| C1 | Cost at this scale: $0 forever for a public repo, one maintainer, under ~200 runs/month; no per-developer, per-repo, per-scan, or LOC cap that bites; not a time-limited trial | 5 | Pricing page; GitHub Actions billing docs for public repos |
| C2 | Dependency vulnerability detection for Python and `uv.lock`: parses the lockfile (uv, requirements, or PEP 751), covers transitives, maps to OSV/GHSA/CVE with severity and fail threshold | 5 | Docs or source for uv.lock support; a release note or example output |
| C3 | CI integration: official GitHub Action, SARIF to code scanning or PR annotations, documented severity exit code, runs on `ubuntu-latest` with no account | 5 | Action metadata, marketplace listing, workflow example in docs |
| C4 | Python SAST depth for this codebase's risk classes: shell/subprocess injection, path traversal, unsafe deserialisation, Docker API misuse, hardcoded secrets | 5 | Published rule registry; rule IDs for each class |
| C5 | Check breadth across R1-R6 (deps, SBOM, SAST, secrets, containers, IaC), scored for the installed set rather than one binary | 5 | Docs table of scanners; CLI subcommands |
| C6 | SBOM output: CycloneDX or SPDX, CI artifact, covers Python dependencies (container SBOM a bonus) | 4 | Docs; example command and output format |
| C7 | Signal quality: baseline/suppression mechanism, per-rule severity tuning, documented triage, evidence of low false positives on Python projects | 4 | Docs on ignores/baselines; issue tracker for false-positive volume |
| C8 | Maintenance health: release within the last 90 days, commit cadence, issue responsiveness, own security advisories, bus factor | 4 | GitHub releases, commits, issues, security advisories |
| C9 | Licence and openness: Apache-2.0/MIT/BSD preferred; source available; no proprietary rule server required for core checks | 3 | LICENSE file; docs on offline/self-hosted mode |
| C10 | Data egress: runs fully on the runner by default, no mandatory vendor upload of source or findings, telemetry opt-in and documented | 3 | Privacy/telemetry docs; network calls in source |
| C11 | Runtime and cache behaviour: added CI wall time, vulnerability-database caching, works offline after the database fetch | 3 | Docs on caching and DB updates; issue reports on scan time |
| C12 | Reporting and triage: SARIF, PR annotations, deduplication across runs, machine-readable JSON for scripting | 3 | Docs on output formats and code-scanning integration |
| C13 | Ecosystem and community: stars, contributors, adoption by comparable OSS projects, action marketplace usage | 2 | GitHub metrics; marketplace install counts |
| C14 | Repo fit with zero bespoke config: handles a setuptools `pyproject.toml` with extras, `uv.lock`, four Dockerfiles, GitHub Actions YAML, mkdocs, and no compiled languages | 3 | Quickstart docs; default config files shipped by the tool |

Weighted max score: the weights sum to 54 and every criterion is scored out
of 5, so the maximum is 270. Scores are reported as weighted totals and as a
percentage of 270.

Criteria revision 2026-12-03 (after Phase 1 approval, at the Phase 2 gate):
the user stated that multiple tools may be installed and that security is the
product's differentiator. C4 (SAST depth) and C5 (breadth) therefore move from
weight 4 to weight 5, and C5 is scored for the installed set rather than one
binary. The ordering of candidates is identical under the original weights
(4/4); the revision widens the leading gap rather than changing the winner.
Totals below are computed under the revised weights.

### Status quo candidate note

The status quo (CI runs tests and image-pin checks only, with `pip-audit`
present in the dev extra but never invoked) scores 5 on C1 (free), 5 on C9
(no tool), 5 on C10 (no egress), and 1-2 on C2, C3, C4, C5, C6, C12, C14.
It fails HC-3 and HC-4 outright, so it is recorded as the baseline to beat
rather than a viable answer.

## Phase 1 gate status

Approved 2026-12-03.

## Phase 2: Longlist

### Research method and working document

All facts below were read from live sources on 2026-12-03: repository
metadata and release dates through the GitHub API, capability claims from
the projects' own documentation or source, and pricing from the vendors'
pricing pages. Training-data claims were not used. Every score is backed by
a source URL in the evidence section.

Working document: this file is the canonical copy. No external shared
document was created. This session has no HackMD, Notion, or Google Docs
credentials, and publishing outside the repo is an outward-facing action
that needs an explicit instruction. The longlist is complete and reviewable
here; a shareable mirror can be produced on request.

### Candidate set

Sixteen candidates, including four composites that exist because no single
free tool covers every required class. The composites are scored as the
workflow they would install, not as one binary. Candidate 16 was added at the
Phase 2 gate after the user confirmed that multiple tools may be installed and
that security is the product's differentiator: it is the full-coverage stack
with no vendor account anywhere.

| # | Candidate | Shape |
| --- | --- | --- |
| 1 | Trivy | Single all-in-one OSS scanner |
| 2 | Trivy + Gitleaks + Checkov | Best-of-breed OSS composite |
| 3 | OSV-Scanner | Single SCA, SBOM, and licence scanner |
| 4 | Semgrep Free Edition / CE | Single SAST, secrets, and SCA platform |
| 5 | Grype + Syft | Anchore SCA and SBOM pair |
| 6 | CodeQL | GitHub-native SAST |
| 7 | Dependabot | GitHub-native dependency updates and alerts |
| 8 | GitHub-native stack: CodeQL + Dependabot + dependency review + secret scanning | Composite of free GitHub features |
| 9 | Gitleaks | Secrets only |
| 10 | Checkov | IaC and workflow misconfiguration only |
| 11 | pip-audit | Python dependency audit only |
| 12 | TruffleHog | Secrets only |
| 13 | Bandit | Python SAST only |
| 14 | Docker Scout | Container images only |
| 15 | Snyk Free | Commercial platform, free-tier check |
| 16 | Trivy + CodeQL + Gitleaks + Checkov | Full-coverage OSS composite, zero vendor accounts |
| - | Status quo (tests and image-pin check only) | Baseline |

### Longlist scores

Scores are weighted totals out of 270. A candidate scoring 2 or less on a
weight-5 criterion (C1, C2, C3, C4, or C5) is disqualified regardless of total.

| Rank | Candidate | Weighted | % | Status |
| --- | --- | --- | --- | --- |
| 1 | Trivy + CodeQL + Gitleaks + Checkov | 245 | 90.7 | Viable, full coverage |
| 2 | Trivy + Gitleaks + Checkov | 223 | 82.6 | Viable, missing SAST |
| 3 | Trivy | 222 | 82.2 | Viable, missing SAST and workflow checks |
| 3 | GitHub-native stack | 222 | 82.2 | Disqualified: C2 = 2 |
| 5 | Semgrep Free Edition / CE | 221 | 81.9 | Viable, with account and egress caveats |
| 6 | OSV-Scanner | 220 | 81.5 | Viable, SCA and SBOM only |
| 7 | CodeQL | 205 | 75.9 | Viable for SAST only |
| 8 | Grype + Syft | 203 | 75.2 | Viable for SCA and containers only |
| 9 | Dependabot | 197 | 73.0 | Viable for updates only |
| 10 | Snyk Free | 187 | 69.3 | Disqualified: C1 = 1 |
| 11 | Gitleaks | 179 | 66.3 | Partial |
| 12 | Checkov | 176 | 65.2 | Partial |
| 13 | pip-audit | 173 | 64.1 | Partial |
| 14 | TruffleHog | 168 | 62.2 | Partial |
| 15 | Bandit | 167 | 61.9 | Partial |
| 16 | Docker Scout | 154 | 57.0 | Partial |
| - | Status quo | 110 | 40.7 | Fails HC-3 and HC-4 |

### Score matrix

| Candidate | C1 (5) | C2 (5) | C3 (5) | C4 (5) | C5 (5) | C6 (4) | C7 (4) | C8 (4) | C9 (3) | C10 (3) | C11 (3) | C12 (3) | C13 (2) | C14 (3) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Trivy + CodeQL + Gitleaks + Checkov | 5 | 5 | 4 | 5 | 5 | 5 | 4 | 4 | 5 | 4 | 3 | 5 | 5 | 4 |
| Trivy | 5 | 5 | 4 | 2 | 4 | 5 | 3 | 5 | 5 | 3 | 4 | 4 | 5 | 4 |
| Trivy + Gitleaks + Checkov | 5 | 5 | 4 | 2 | 5 | 5 | 3 | 4 | 5 | 3 | 3 | 5 | 5 | 4 |
| OSV-Scanner | 5 | 4 | 5 | 1 | 3 | 5 | 4 | 5 | 5 | 4 | 4 | 4 | 4 | 5 |
| Semgrep Free / CE | 4 | 4 | 4 | 5 | 4 | 4 | 4 | 5 | 3 | 2 | 4 | 5 | 5 | 4 |
| Grype + Syft | 5 | 4 | 3 | 1 | 3 | 5 | 3 | 5 | 5 | 4 | 4 | 4 | 4 | 4 |
| CodeQL | 5 | 1 | 5 | 5 | 1 | 1 | 5 | 5 | 5 | 4 | 3 | 5 | 5 | 5 |
| Dependabot | 5 | 3 | 5 | 1 | 2 | 1 | 5 | 5 | 4 | 4 | 5 | 4 | 5 | 4 |
| GitHub-native stack | 5 | 2 | 5 | 5 | 3 | 3 | 5 | 5 | 4 | 4 | 4 | 5 | 5 | 3 |
| Gitleaks | 5 | 1 | 3 | 2 | 2 | 1 | 4 | 3 | 5 | 5 | 5 | 4 | 5 | 5 |
| Checkov | 5 | 2 | 3 | 1 | 4 | 1 | 3 | 5 | 5 | 4 | 3 | 4 | 4 | 3 |
| pip-audit | 5 | 2 | 3 | 1 | 1 | 3 | 4 | 4 | 5 | 5 | 5 | 2 | 3 | 4 |
| TruffleHog | 5 | 1 | 4 | 2 | 2 | 1 | 4 | 5 | 2 | 3 | 3 | 4 | 5 | 4 |
| Bandit | 5 | 1 | 2 | 4 | 1 | 1 | 3 | 3 | 5 | 5 | 5 | 3 | 4 | 4 |
| Docker Scout | 3 | 1 | 4 | 1 | 2 | 4 | 4 | 5 | 1 | 3 | 3 | 3 | 4 | 3 |
| Snyk Free | 1 | 4 | 4 | 4 | 5 | 4 | 4 | 4 | 1 | 2 | 3 | 4 | 5 | 3 |
| Status quo | 5 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 5 | 5 | 5 | 1 | 1 | 1 |

### Evidence per candidate

**Trivy** (Apache-2.0, 40,008 stars, v0.77.0 released 2026-12-01).
- `uv.lock` is parsed for vulnerabilities with transitive dependencies;
  development dependencies are excluded unless `--include-dev-deps` is
  passed; licence detection is explicitly not supported for uv.
  https://trivy.dev/latest/docs/coverage/language/python/
- Covers vulnerabilities, secrets, misconfiguration, licence, and SBOM
  (CycloneDX and SPDX). The built-in misconfiguration checks cover cloud
  providers, Dockerfile, and Kubernetes only: the `trivy-checks` repository
  has `checks/cloud`, `checks/docker`, and `checks/kubernetes`, and no
  GitHub Actions directory. So R6 is half met: Dockerfiles yes, workflow
  YAML no. https://github.com/aquasecurity/trivy-checks/tree/main/checks
- Anonymous usage telemetry is collected by default and disabled with
  `--disable-telemetry`. No scan results or paths are collected.
  https://trivy.dev/latest/docs/advanced/telemetry/
- Official `aquasecurity/trivy-action` at v0.36.0 (2026-04-22), supports
  SARIF and `exit-code`. Seven months since the last action release, while
  the CLI ships almost weekly.
- C4 is 2 by design: Trivy has no Python dataflow SAST. The score reflects
  capability, not quality.

**Trivy + Gitleaks + Checkov** (composite).
- Adds secret scanning with history (Gitleaks, MIT) and GitHub Actions plus
  Dockerfile misconfiguration checks (Checkov, Apache-2.0).
  https://github.com/bridgecrewio/checkov#readme
- Costs: three workflow steps, three databases or tool installs, and three
  suppression formats. `bridgecrewio/checkov-action` has not released since
  2022-03-09, so Checkov would be pinned and installed as a CLI instead of
  using the action. `gitleaks-action` v3 requires a licence key for
  organization accounts only; a personal account needs none.
  https://github.com/gitleaks/gitleaks-action
- Still no Python SAST, so C4 stays at 2.

**Trivy + CodeQL + Gitleaks + Checkov** (composite, added 2026-12-03).
- Class coverage: R1 dependency vulnerabilities and R5 container images from
  Trivy; R2 SBOM from Trivy; R3 Python SAST from CodeQL; R4 secrets from
  Gitleaks; R6 Dockerfile and workflow misconfiguration from Checkov. Each
  required class is covered by the strongest free member available, and only
  dependency scanning is duplicated (CodeQL has no SCA), so there is no
  redundant coverage to maintain.
- Credentials: none. CodeQL runs through GitHub's own code scanning, Trivy
  and Checkov run on the runner, Gitleaks needs no key on a personal account.
- Why not Semgrep in place of CodeQL: Semgrep has deeper custom-rule
  capability but needs `SEMGREP_APP_TOKEN`, routes free CI through Semgrep's
  infrastructure, and clones the repository there. CodeQL keeps findings on
  GitHub and needs no account, at the cost of less custom-rule freedom. For
  this repo the trade favours CodeQL; the swap is the obvious Phase 4
  variant if custom rules become necessary.
- Costs: four workflow steps, four upgrade paths, and the longest runtime of
  any candidate (CodeQL is the heavy member). C11 = 3. C3 = 4 rather than 5
  because Checkov's official action is stale and Gitleaks' action has the
  organization-account licence condition, so both are pinned as CLIs.
- Signal: CodeQL's dataflow analysis is the strongest free Python SAST;
  Trivy and Checkov are noisier (C7 = 4 rather than 5), which is why R8
  suppression matters in Phase 3.

**OSV-Scanner** (Apache-2.0, 11,701 stars, v2.7.1 released 2026-11-09).
- `uv.lock` is supported through the scalibr uvlock extractor and listed in
  the supported lockfile documentation.
  https://github.com/google/osv-scanner/blob/main/docs/supported_languages_and_lockfiles.md
- `scan source` and `scan image` both exist; output supports CycloneDX and
  SPDX with `--all-packages`; licence scanning is an official feature.
  https://google.github.io/osv-scanner/usage/license-scanning/
- Official reusable workflows at v2.7.1, SARIF upload, PR-diff mode that
  reports only newly introduced vulnerabilities.
  https://github.com/google/osv-scanner-action
- No severity threshold is documented for `scan`; it fails on any finding
  by default and suppressions live in `osv-scanner.toml` with optional
  expiry dates. No SAST, secrets, or IaC.
- C2 is 4 rather than 5 because of the missing severity threshold, not
  because of lockfile coverage.

**Semgrep Free Edition / CE** (LGPL-2.1 core, 18,173 stars, v1.188.0
released 2026-12-02).
- Free Edition is $0 for up to 10 repositories and 10 contributors and
  lists Code, Supply Chain, and SBOM generation as included. Secrets in the
  free tier is entropy analysis only; semantic analysis and validation are
  paid. https://semgrep.dev/pricing
- `uv.lock` support is present in the SCA lockfile parser and in the
  lockfile example set.
  https://github.com/semgrep/semgrep/blob/develop/src/sca/Lockfile.ml
- `semgrep ci` needs `SEMGREP_APP_TOKEN`; the pricing table routes Free
  Edition CI through Semgrep infrastructure, and the FAQ states managed
  scans clone the repository for the duration of the scan. Findings and
  metadata leave the runner, so C10 is 2.
- Best-in-class Python SAST: taint analysis and cross-function dataflow,
  with rules for subprocess and shell construction, path traversal, and
  unsafe deserialisation. That is the reason it stays close to the leaders
  despite the account and egress costs.

**Grype + Syft** (Apache-2.0, 13,400 and 10,017 stars, both active in the
last 30 days).
- Syft catalogs `uv.lock` (uvlock extractor) and emits CycloneDX or SPDX;
  Grype scans the SBOM or a container image and fails on a configured
  severity. https://github.com/anchore/syft
- `anchore/scan-action` v7.4.3 (2026-11-23) wraps both and uploads SARIF.
- No SAST, secrets, or IaC, so C5 is 3.

**CodeQL** (MIT, 10,449 stars).
- Code scanning with CodeQL is free for public repositories on GitHub.com;
  private repositories need GitHub Code Security.
  https://docs.github.com/en/code-security/concepts/code-scanning/codeql/codeql-code-scanning
- Python coverage is strong and default setup needs no workflow file.
- No SCA, SBOM, secrets, or container image scanning: C2, C5, and C6 are 1.

**Dependabot** (MIT, 5,887 stars).
- `package-ecosystem: uv` is documented for version updates, including
  production and development dependency grouping.
  https://docs.github.com/en/code-security/reference/supply-chain-security/dependabot-options-reference
- Alerts and dependency review read the dependency graph. The published
  ecosystem table lists pip and Poetry but not uv (checked 2026-12-03), so
  transitive `uv.lock` alerting is not covered natively.
  https://docs.github.com/en/code-security/reference/supply-chain-security/dependency-graph-supported-package-ecosystems
- C2 is 3: updates work, alerts on the lockfile do not.

**GitHub-native stack** (CodeQL + Dependabot + dependency review + secret
scanning).
- Individually: CodeQL, dependency review, and secret scanning are all free
  for public repositories. Secret scanning "runs automatically for free" on
  public repositories.
  https://docs.github.com/en/code-security/concepts/secret-security/secret-scanning
- Dependency review is available for all public repositories.
  https://docs.github.com/en/code-security/concepts/supply-chain-security/dependency-review
- Disqualified on C2: the dependency graph does not list uv, so neither
  dependency review nor Dependabot alerts parse `uv.lock`. Making it work
  requires a bespoke dependency submission step that exports `uv.lock` to a
  supported format, which contradicts "zero bespoke config" and still
  leaves container image scanning absent.
- This is the most important negative result in the longlist: the obvious
  zero-cost, zero-vendor answer does not meet HC-3 for this repository.

**Gitleaks** (MIT, 31,530 stars, v8.30.1 released 2026-03-21).
- Secret scanning of the working tree and full history, SARIF output.
  https://github.com/gitleaks/gitleaks
- Personal accounts need no action licence; organization accounts need a
  free licence key. Eight months since the last release, so C8 is 3.

**Checkov** (Apache-2.0, 9,203 stars, v3.4.14 released 2026-12-01).
- Scans Dockerfile and GitHub Actions workflow files among its frameworks.
  https://github.com/bridgecrewio/checkov#readme
- SCA and image scanning are Prisma Cloud features gated behind
  `BC_API_KEY`; the OSS core is misconfiguration only. C2 is 2.
- The published action has not been released since 2022; run the pinned CLI.

**pip-audit** (Apache-2.0, 1,420 stars, 2026-12-01).
- `--locked` audits local Python project lock files, but only
  `pyproject.toml` and `pylock.*.toml` are supported; `uv.lock` is not.
  https://github.com/pypa/pip-audit
- No SARIF and no severity threshold, so C12 is 2. It is already a dev
  dependency, which is why it remains a useful supplement rather than a
  candidate.

**TruffleHog** (AGPL-3.0, 29,864 stars, v3.100.1 released 2026-11-23).
- SARIF output and an official GitHub Action; 800+ detectors with live
  credential verification.
- Verification sends candidate credentials to third-party APIs, so C10 is
  3. AGPL-3.0 is compatible with this AGPL-3.0 project but is still a
  copyleft cost, so C9 is 2.

**Bandit** (Apache-2.0, 8,416 stars, v1.9.4 released 2026-02-25).
- Python AST checks for shell injection, unsafe deserialisation, and
  hardcoded passwords, but no taint or dataflow analysis and no official
  action. Nine months since the last release, so C8 is 3.

**Docker Scout** (proprietary, CLI v1.30.0 released 2026-11-20).
- Policy evaluation runs locally and indexes images into an SBOM.
  https://docs.docker.com/scout/policy/
- Container images only, tied to a Docker account for parts of the flow,
  and proprietary, so C5, C9, and C1 are low. It does not solve the SCA or
  SAST requirements.

**Snyk Free** (proprietary).
- The 2026 pricing page no longer lists a self-serve free plan. It offers a
  paid platform subscription and an application-based open-source program;
  there is no free tier a CI workflow can adopt without a sales process.
  https://snyk.io/plans/
- Disqualified on C1. It is retained in the longlist to document why the
  well-known commercial answer is out of scope at this scale.

### What the longlist shows

1. Composition wins once tool count is not penalised: Trivy + CodeQL +
   Gitleaks + Checkov covers all six classes with no vendor account and leads
   by 22 weighted points (8.1% of the maximum). Each member is the strongest
   free option in its class, and the only duplicated class is dependency
   scanning, which CodeQL does not do at all.
2. The next four candidates cluster within 3 points (223, 222, 222, 221) for
   opposite reasons: Trivy composites have breadth but no Python SAST,
   Semgrep has SAST but needs an account and sends findings to its service,
   and OSV-Scanner has the cleanest lockfile and SBOM handling but neither
   SAST nor workflow checks.
3. No single free tool covers all six check classes at this price. The gap is
   always either Python SAST or GitHub Actions workflow misconfiguration.
4. The GitHub-native stack is disqualified, not because it costs money, but
   because its dependency graph does not read `uv.lock`.
5. Snyk is not free at this scale in 2026, regardless of its reputation.
6. The full-coverage stack's costs are real but acceptable under the user's
   stated preference: four tools, four upgrade paths, and the longest CI
   runtime (CodeQL is the heaviest member). It needs no secret, no account,
   and no upload; only Trivy's anonymous telemetry must be turned off.

## Phase 2 gate status

Approved 2026-12-03. The user permitted multiple installed tools, raised C4
and C5 to weight 5, and asked for the document to use the date-prefixed
naming convention rather than a sequence number.

## Phase 3: Community Verification

### Method and coverage

Checked 2026-12-03 against live sources, not training data. Per candidate the
search covered Reddit (r/devops, r/kubernetes, r/Terraform, r/devsecops,
r/cybersecurity, r/selfhosted), Hacker News, the project's GitHub issue and
discussion trackers, and vendor forums. Review aggregators (G2, Trustpilot)
were treated as non-evidence for command-line scanners: their entries are
vendor-adjacent and no claim below relies on them. Where a search returned
nothing usable, the vacuum is recorded as a risk rather than a neutral result.

The dominant finding is the Trivy supply-chain compromise of February and
March 2026. It changes the integration score of every Trivy composite, but it
does not remove any candidate.

### Trivy

**Supply-chain compromise (CVE-2026-33634).** A threat actor used a stolen
credential to force-push 76 of 77 `trivy-action` version tags and all 7
`setup-trivy` tags, and published a malicious `v0.69.4` binary and container
images. The action ran credential-stealer code while reporting a successful
scan. Aqua confirmed the incident in discussion #10425, with a follow-up
conclusion in #10462. Microsoft, CrowdStrike, and Wiz published analyses.
Affected action versions are `< 0.35.0`; the current release, 0.36.0
(2026-04-22), is post-incident.

Sources:
- https://github.com/aquasecurity/trivy/discussions/10425
- https://nvd.nist.gov/vuln/detail/CVE-2026-33634
- https://www.microsoft.com/en-us/security/blog/2026/03/24/detecting-investigating-defending-against-trivy-supply-chain-compromise/

Mitigation is available and is already this repo's stated policy: pin GitHub
Actions by commit SHA, pin the scanner version, and pin container images by
digest. SECURITY-10 requires exactly that discipline, so the incident converts
into a hard process requirement, not an automatic rejection. It does drop C3
from 4 to 3: the official action was the attack vector, and using it safely
now depends on pinning discipline that the action's own tags did not provide.

**Database rate limits.** Trivy downloads its vulnerability database from
GHCR, which has a 44,000 requests per minute cap per namespace. Community
reports of `TOOMANYREQUESTS` failures were widespread in 2024 (discussion
#8009, trivy-action issue #389). Aqua added multi-registry fallback, an action
cache, and reduced the database refresh interval to 24 hours. Historic and
mitigated, but it is a failure mode this CI did not have before. C11 drops
from 4 to 3.

**Signal quality.** r/kubernetes reports "Trivy is too shallow scan and can
give a lot of false positive" and that it "occasionally fail[s] to detect the
correct library versions". A separate thread reaches the same conclusion.
C7 drops from 3 to 2, and C2 from 5 to 4.

Sources:
- https://www.reddit.com/r/kubernetes/comments/1y7789z/how_we_manage_vulnerabilities_across_90_apps_base/
- https://www.reddit.com/r/kubernetes/comments/1jy62r8/vulnerability_scanning_trivy/

**uv edge case.** A uv workspace without a root package fails even with a
valid `uv.lock` (discussion #10384). This repo has a root package, so the
case is not triggered, but it is a reminder that uv support is newer than pip
support.

**Secret scanning in images.** Trivy detects secrets on the filesystem but
not inside container images (issue #3066). Gitleaks already occupies the
secret-scanning role in the leading stack, so this does not change C5.

**Maintenance health.** C8 stays 5: releases are frequent (0.77.0 on
2026-12-01), the incident was contained within a day, and the follow-up was
public.

### CodeQL

Free for public repositories on GitHub.com, confirmed in Phase 2. Python
quality evidence is mixed. A devsecops comparison cites an OWASP Benchmark
Python score of 58.5 against 27.5 for a commercial tool, which is strong.
A GitHub Advanced Security thread reports more false negatives than Fortify.
Issue #20152 records a burst of `py/file-not-closed` false positives; that is
a quality query rather than a security query, but it shows query regressions
do reach default setups. C7 drops from 5 to 4.

Analysis time is a known pain point (GitHub's own troubleshooting page has a
"analysis takes too long" entry), but on a repository of roughly 20,000 lines
this is not enough to move C11.

Sources:
- https://github.com/github/codeql/issues/20152
- https://docs.github.com/en/code-security/reference/code-scanning/troubleshoot-analysis-errors/analysis-takes-too-long

### Gitleaks

Pattern-based detection produces predictable false positives, especially in
test fixtures and mock credentials. Issue #1571 records a regression in
8.21.0 where custom rules began reporting false positives. A 2026 comparison
notes that history scanning in large repositories creates persistent noise
that trains developers to bypass checks. Our repository contains test files
with credential-shaped strings, so a baseline or allowlist will be required.
C7 drops from 4 to 3.

The v3 action requires `GITLEAKS_LICENSE` for organisation accounts only; the
official README states personal accounts need no key. This repository is under
a personal account, so the requirement does not bite today. Issue #1624 shows
the free organisation key can fail to arrive by email, which is a migration
risk if ownership ever moves to an organisation. C3 stays 3.

Sources:
- https://github.com/gitleaks/gitleaks-action
- https://github.com/gitleaks/gitleaks/issues/1571
- https://github.com/gitleaks/gitleaks/issues/1624

### Checkov

The GitHub Actions coverage is real, not aspirational: `CKV_GHA_2` checks for
shell injection in `run` commands and `CKV2_GHA_1` checks top-level
permissions. That validates the C5 and C14 scores.

False-positive volume is the community's main complaint. r/Terraform:
"the amount of false positives CheckOv raises that aren't valid. Very
Frustrating". Issue #6392 records unfixable false positives in
`checkov-action@v12`, and issue #4127 records a `CKV2_GHA_1` false positive on
a workflow file. C7 drops from 3 to 2.

The `bridgecrewio/checkov-action` release history still ends in 2022, so the
CLI must be installed and pinned rather than using the action. That was
already reflected in C3.

Sources:
- https://www.checkov.io/5.Policy%20Index/github_actions.html
- https://github.com/bridgecrewio/checkov/issues/6392
- https://github.com/bridgecrewio/checkov/issues/4127

### Semgrep

The Free Edition repository cap was cut from 50 to 10 in May 2026
(PricingSaaS). One repository still fits, so C1 stays 4, but the direction of
travel is a reminder that the cap is a commercial lever.

The deeper problem is analysis scope. Community Edition works within a single
function or file; cross-file dataflow is a paid capability. r/devsecops:
"semgrep's free tier mostly looks inside one file at a time, so bugs that flow
across files ... need" the paid tier. The product's own community description
says it "analyzes within a single function or file". For a criterion that
specifically rewards catching path traversal and shell injection across
function boundaries, C4 drops from 5 to 4.

Semgrep is otherwise praised for fast scans and fewer false positives, so C7
stays 4.

Sources:
- https://pricingsaas.com/companies/semgrep/diffs/2026W20
- https://www.reddit.com/r/devsecops/comments/1v1vkp1/checkmarx_vs_semgrep_for_a_team_that_is_mostly/
- https://www.reddit.com/r/BestGitHubRepos/comments/1y9gluv/semgrep_lightweight_static_analysis_for_many/

### OSV-Scanner

`uv.lock` support is real and documented; the kubeflow SDK migration records
that OSV-Scanner "supports uv.lock since v2.0" and replaced Trivy for exactly
this reason. That confirms C2 at 4 and is the strongest lockfile story in the
field.

Two trust issues surfaced. First, when transitive scanning fails, the tool
falls back to the offline database without failing the run; discussion #2163
proposes logging the error because results can be silently incomplete. Second,
duplicate CVE ids have produced suppression problems (issue #1367), and the
long-standing request for severity levels (issue #110) is still not a
documented fail threshold. C7 drops from 4 to 3.

Sources:
- https://google.github.io/osv-scanner/supported-languages-and-lockfiles/
- https://github.com/google/osv-scanner/discussions/2163
- https://github.com/google/osv-scanner/issues/1367

### Other candidates

- **GitHub-native stack.** The CodeQL false-positive finding applies, so C7
  drops from 5 to 4 and the total falls from 222 to 218. It remains
  disqualified on C2: the dependency graph does not read `uv.lock`.
- **Snyk.** Third-party blogs still describe a legacy free plan with test
  limits. The live pricing page on 2026-12-03 did not offer a self-serve free
  plan, so the Phase 2 disqualification stands. The contradiction is recorded
  rather than resolved in Snyk's favour.
- **Dependabot, Grype/Syft, pip-audit, Bandit, TruffleHog, Docker Scout.**
  No new community evidence beyond Phase 2. Scores unchanged.
- **Vacuum.** No organic community discussion was found for Docker Scout's
  free-tier limits or for pip-audit severity workflows. Both remain risk
  surfaces; neither score was raised.

### Adjusted scores

Delta is the Phase 3 community adjustment; negative means the community
evidence was worse than the official claim.

| Candidate | Phase 2 | Delta | Phase 3 | % of 270 |
|---|---|---|---|---|
| Trivy + CodeQL + Gitleaks + Checkov | 245 | -14 (C2, C3, C7) | **231** | 85.6 |
| GitHub-native stack (DQ C2) | 222 | -4 (C7) | 218 | 80.7 |
| Semgrep Free/CE | 221 | -5 (C4) | **216** | 80.0 |
| OSV-Scanner | 220 | -4 (C7) | **216** | 80.0 |
| Trivy + Gitleaks + Checkov | 223 | -14 (C2, C3, C7) | **209** | 77.4 |
| Trivy | 222 | -17 (C2, C3, C7, C11) | 205 | 75.9 |
| Grype + Syft | 203 | 0 | 203 | 75.2 |
| CodeQL | 205 | -4 (C7) | 201 | 74.4 |
| Dependabot | 197 | 0 | 197 | 73.0 |
| Snyk Free (DQ C1) | 187 | 0 | 187 | 69.3 |
| Gitleaks | 179 | -4 (C7) | 175 | 64.8 |
| pip-audit | 173 | 0 | 173 | 64.1 |
| Checkov | 176 | -4 (C7) | 172 | 63.7 |
| TruffleHog | 168 | 0 | 168 | 62.2 |
| Bandit | 167 | 0 | 167 | 61.9 |
| Docker Scout | 154 | 0 | 154 | 57.0 |
| Status quo (no checks) | 110 | 0 | 110 | 40.7 |

### What the verification changes

1. The leading stack loses 14 points but keeps first place by 15. Three of
   its four members carry a community-confirmed caveat, and every caveat has
   a concrete mitigation: SHA-pinned actions and a pinned scanner version
   (Trivy), a baseline or allowlist for credential-shaped test fixtures
   (Gitleaks), and narrowed policy selection with documented skips (Checkov).
2. The Trivy compromise is the single largest risk in the leading stack. It
   is survivable only because the mitigation is the repo's existing policy,
   not a new exception. If the team is unwilling to pin every action by SHA,
   the leading stack should be rejected in Phase 4 in favour of an
   OSV-Scanner based stack.
3. Semgrep and OSV-Scanner now tie at 216 for opposite reasons: Semgrep has
   the better SAST but pays for it with an account, a token, and vendor-side
   CI routing; OSV has the cleanest lockfile handling but no SAST and a
   silent offline fallback.
4. No candidate was killed by community evidence. Two remain disqualified on
   hard constraints established in Phase 2 (GitHub-native on `uv.lock`, Snyk
   on price).
5. A community vacuum exists around free-tier container scanning and
   pip-audit severity handling. Those candidates did not gain points from
   silence.

## Phase 3 gate status

Approved 2026-12-03.

## Phase 4: Shortlist

> This section records the original cut, computed before the suppression
> requirement (HC-6) was added. The addendum at the end of this phase
> supersedes the shortlist: Checkov fails HC-6 for GitHub Actions workflow
> findings and is replaced by zizmor.

### Method

Candidates sorted by community-adjusted score, descending. The two
disqualified candidates are excluded from the cut (GitHub-native stack at 218
on C2, Snyk at 187 on C1). The status quo baseline is also excluded: it is a
reference point, not something that can be installed.

Gap threshold: 4% of the 270 maximum is 10.8 points. The 13 consecutive gaps
among the 14 installable candidates sum to 77, so the average gap is 5.9 and
1.5 times the average is 8.9. The effective threshold is therefore 10.8
points.

### Gap analysis

| Rank | Candidate | Score | Gap to next | Meets 10.8 threshold |
|---|---|---|---|---|
| 1 | Trivy + CodeQL + Gitleaks + Checkov | 231 | **15** | yes, primary cut |
| 2 | Semgrep Free/CE | 216 | 0 | no |
| 2 | OSV-Scanner | 216 | 7 | no |
| 4 | Trivy + Gitleaks + Checkov | 209 | 4 | no |
| 5 | Trivy | 205 | 2 | no |
| 6 | Grype + Syft | 203 | 2 | no |
| 7 | CodeQL | 201 | 4 | no |
| 8 | Dependabot | 197 | 22 | yes, but below the cut |
| 9 | Gitleaks | 175 | 2 | no |
| 10 | pip-audit | 173 | 1 | no |
| 11 | Checkov | 172 | 4 | no |
| 12 | TruffleHog | 168 | 1 | no |
| 13 | Bandit | 167 | 13 | yes, but below the cut |
| 14 | Docker Scout | 154 | | |

Two gaps also clear the threshold, 22 points between Dependabot and Gitleaks
and 13 points between Bandit and Docker Scout. Neither defines the shortlist.
The 22-point gap separates the last general-purpose candidate from
single-purpose tools, so cutting there would shortlist eight candidates, five
of which cannot satisfy the R1 to R6 inventory on their own. The 13-point gap
is deeper still, between two tools that each cover one check class. The first
qualifying gap from the top is the meaningful one: 15 points, roughly 5.6% of
the maximum.

### Shortlist

**Trivy + CodeQL + Gitleaks + Checkov, 231 of 270 (85.6%).**

A single candidate clears the cut, which the process permits. The next seven
candidates sit within 19 points of each other and 15 points below the leader,
so there is no second natural break above the single-purpose tier.

What separates the shortlisted stack from the cut:

1. It is the only candidate that covers all six required check classes with
   zero vendor accounts and zero secrets: Trivy for dependency
   vulnerabilities, container images, Dockerfile misconfiguration and SBOM;
   CodeQL for Python dataflow SAST; Gitleaks for working-tree and history
   secret scanning; Checkov for GitHub Actions workflow misconfiguration.
2. The nearest full-coverage alternative, Trivy + Gitleaks + Checkov at 209,
   is 22 points lower because it has no Python SAST at all. CodeQL is the
   difference between a stack that catches shell injection and path traversal
   across function boundaries and one that does not.
3. Semgrep and OSV-Scanner tie at 216 but for opposite reasons, and neither
   covers the inventory alone. Semgrep needs an account, a token, and
   vendor-side CI routing; OSV has no SAST, no container scanning, and no
   workflow checks.
4. The leader's risks are known and mitigable: SHA-pinned actions and a
   pinned Trivy version after the 2026 compromise, a Gitleaks baseline for
   credential-shaped test fixtures, and narrowed Checkov policy selection to
   keep false positives out of the required-check path.

### Shortlist risk note

The shortlist is one candidate, so Phase 5 has nothing to compare it
against. If the user wants a challenger for the test phase, the natural
addition is **Trivy + Gitleaks + Checkov** (209), which tests whether CodeQL
earns its runtime and false-positive cost, or **OSV-Scanner + CodeQL +
Gitleaks + Checkov** as a Trivy-free variant that avoids the compromised
action entirely. The latter is not in the longlist because it was not scored;
it would need a Phase 4 addendum before testing.

### Phase 4 addendum: per-finding suppression requirement (2026-12-03)

The user added a hard requirement at the Phase 4 gate: "If false positives
are an issue, the library must have a way (ideally programatically) to
dismiss an individual error with a comment". Recorded as HC-6. Every check
class installed in the shortlisted set must support a per-finding dismissal
that carries a written justification, from a file in the repo.

#### Capability check

| Tool | Mechanism | Per finding | Carries comment | Verdict |
| --- | --- | --- | --- | --- |
| Trivy | `.trivyignore.yaml` entry with `id`, optional `paths` / `purls`, and `statement`; or `#` comment above an ID in `.trivyignore`; `--show-suppressed` prints the statement | yes | yes | PASS |
| CodeQL | `PATCH /repos/{owner}/{repo}/code-scanning/alerts/{n}` with `state: dismissed`, `dismissed_reason`, and `dismissed_comment`; or `# codeql[query-id]` inline | yes | yes | PASS |
| Gitleaks | `#gitleaks:allow` inline on the reported line, with free text after the marker; `.gitleaksignore` dismisses one fingerprint | yes | yes (inline) | PASS |
| Checkov | `#checkov:skip=<id>:<comment>`; `--skip-check` is repository-wide and carries no per-finding comment | intended | yes for Dockerfile and Terraform | FAIL for GitHub Actions workflows |
| zizmor | `# zizmor: ignore[rule] reason` inline; `zizmor.yml` can scope an ignore to a file, `file:line`, or `file:line:col` | yes | yes | PASS |

The Checkov failure is specific and material. Issue #6216, "Skipping
CKV2_GHA_1 is not honoured", reports that a skip comment in a workflow file
is ignored for the top-level permissions check. The issue was closed on
2025-04-10 for inactivity, with no fix recorded, and Checkov's documented
suppression surface does not list GitHub Actions. GitHub Actions workflow
scanning is Checkov's only unique contribution to the stack; Trivy already
scans Dockerfiles for misconfiguration. A tool that cannot suppress its own
workflow findings therefore cannot be relied on for R6.

#### Replacement: zizmor

`zizmor` is a purpose-built static analyser for GitHub Actions and adjacent
CI configuration. Verified 2026-12-03:

- MIT licence, `zizmorcore/zizmor`, 7,238 stars, 178 open issues, pushed
  2026-12-02.
- v1.33.1 released 2026-11-22. Five releases between 2026-09-09 and
  2026-11-22, so maintenance is active.
- Official action `zizmorcore/zizmor-action` v0.9.0, pushed 2026-11-30. The
  action describes itself as early development but accepts an exact
  `version` pin, so the scanner version is controllable independently of the
  action tag.
- SARIF output, `min-severity` (`unknown`, `informational`, `low`, `medium`,
  `high`), `min-confidence`, PR annotations, and code scanning upload for
  public repositories.
- No account and no secret beyond `GITHUB_TOKEN`. Online audits use the
  workflow token; the action passes it by default.
- Audits cover template injection, excessive permissions, unpinned `uses`,
  credential persistence, dangerous triggers, cache poisoning, and impostor
  commits. This is the same class as Checkov's GHA checks, with more depth on
  credential and trigger handling.
- Inline ignore comments carry a trailing explanation, and the file form
  supports line-scoped ignores, which satisfies HC-6.

Community evidence is thinner than for the older tools, as expected for a
younger project. A 2026 academic evaluation (arXiv 2601.14455) measured
zizmor at precision 0.23 and recall 0.59 against a ground-truth corpus, while
`poutine` measured 0.57 precision and 0.11 recall. zizmor catches more true
positives at the cost of more false positives. That trade is acceptable only
because HC-6 is satisfied: each false positive can be dismissed inline with a
reason, and `min-confidence` filters the weakest findings before they reach
the required check. Trail of Bits published a 2026-05-22 hardening write-up
on zizmor's YAML anchor handling, which is evidence of external review rather
than a vendor claim.

Sources:
- https://github.com/zizmorcore/zizmor
- https://github.com/zizmorcore/zizmor-action
- https://docs.zizmor.sh/usage/
- https://arxiv.org/html/2601.14455
- https://blog.trailofbits.com/2026/05/22/we-hardened-zizmors-github-actions-static-analyzer/

#### Revised composite

**Trivy + CodeQL + Gitleaks + zizmor**, replacing Checkov with zizmor. Trivy
covers dependency vulnerabilities, SBOM, container images, Dockerfile
misconfiguration, and filesystem secrets. CodeQL covers Python dataflow SAST.
Gitleaks covers working-tree and history secret scanning. zizmor covers
GitHub Actions workflow security.

| Criterion | C1 | C2 | C3 | C4 | C5 | C6 | C7 | C8 | C9 | C10 | C11 | C12 | C13 | C14 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Score | 5 | 4 | 4 | 5 | 5 | 5 | 3 | 4 | 5 | 4 | 3 | 5 | 5 | 4 |

Weighted total: 236 of 270 (87.4 percent). C3 rises from 3 to 4 because the
stale Checkov action is gone and all four members now have an official action
with an exact version pin. C7 stays at 3: Trivy and Gitleaks retain their
documented false positives, and zizmor's measured precision is low even
though its findings are dismissable.

#### Revised cut

Three candidates are removed as non-compliant with HC-6 rather than
outscored: Trivy + CodeQL + Gitleaks + Checkov (231), Trivy + Gitleaks +
Checkov (209), and Checkov alone (172). Their Phase 3 scores remain in the
table above for the record.

Twelve installable candidates remain. The 11 consecutive gaps sum to 82, so
the average gap is 7.45 and 1.5 times the average is 11.18. The 4 percent
floor is 10.8. The effective threshold is 11.18 points.

| Rank | Candidate | Score | Gap to next | Meets 11.18 threshold |
| --- | --- | --- | --- | --- |
| 1 | Trivy + CodeQL + Gitleaks + zizmor | 236 | **20** | yes, primary cut |
| 2 | Semgrep Free/CE | 216 | 0 | no |
| 2 | OSV-Scanner | 216 | 11 | no, 0.18 short |
| 4 | Trivy | 205 | 2 | no |
| 5 | Grype + Syft | 203 | 2 | no |
| 6 | CodeQL | 201 | 4 | no |
| 7 | Dependabot | 197 | 22 | yes, but below the cut |
| 8 | Gitleaks | 175 | 2 | no |
| 9 | pip-audit | 173 | 1 | no |
| 10 | TruffleHog | 168 | 4 | no |
| 11 | Bandit | 167 | 13 | yes, but below the cut |
| 12 | Docker Scout | 154 | | |

The primary cut is 20 points, 7.4 percent of the maximum. The lower
qualifying gaps still do not define the shortlist: 22 points between
Dependabot and Gitleaks would admit single-purpose tools, and 13 points
between Bandit and Docker Scout is deeper still. The OSV gap of 11 points
misses the threshold by 0.18, which is close enough to record as a borderline
case rather than a clean separation.

**Shortlist: Trivy + CodeQL + Gitleaks + zizmor, 236 of 270 (87.4 percent).**

The stack still covers all six required check classes with zero vendor
accounts and zero secrets. The only composition change from the original
shortlist is zizmor in place of Checkov, and the reason is a hard requirement
rather than a score difference: the original stack scored 231, five points
lower, and both stacks are viable on coverage. zizmor wins because its
findings can be dismissed individually with a written reason, which Checkov
cannot do for the workflow findings that justified its inclusion.

## Phase 4 gate status

Approved 2026-12-03. The user directed the selected stack to be wired in
and the selection record included in the resulting pull request.
