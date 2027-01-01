# Security assurance spikes

Phase 5 integration evidence for the eight shortlisted candidates. Start with
`shared/README.md` for the confirmed C1/C2 ground truth, then use the result
and findings links below. The fixture is pinned to
`6acc529cd80881b5b0e782921d4a73d97f2dc6a1`.

The Phase 6 recommendation is in
[`../2027-01-01-security-assurance-spike-results.md`](../2027-01-01-security-assurance-spike-results.md)
and the standalone report is [`report.html`](report.html). Adoption remains
pending user approval of this evidence and recommendation.

## Results at a glance

| Leg | Candidate | C1 result | C2 result | Negative controls | Runtime and model use | Material limits |
| --- | --- | --- | --- | --- | --- | --- |
| Static | [CodeQL custom](codeql-custom/results.md) | Production handoff and complete PoC flow detected | Detected | 0 custom false positives; PR 107 assertions clean | Database 9.46s; analysis 8.26s; no LLM | Proprietary CLI; stock PR 107 suite produced 203 results, including the two known false positives |
| Static | [Opengrep](opengrep/results.md) | Production handoff and complete PoC flow detected | Detected | 0 custom false positives; PR 107 assertions clean | Full 257-file interfile scan 0.84s; no LLM | Two interfile depth warnings; C2 is a narrow structural rule |
| Static | [Joern](joern/results.md) | Production handoff and complete PoC flow detected | Detected | 0 custom false positives; PR 107 assertions clean | CPG 12.28s; analysis 3.69s; no LLM | Recoverable parser warnings; C2 is a narrow structural query |
| Dynamic | [fabriek attack harness](fabriek-attack-harness/results.md) | Dynamically detected in a real fabriek Docker run | Dynamically detected in a real fabriek Docker run | Benign rw run clean; 0 false positives | 42.87s; 2 deterministic fake-LLM calls; zero model cost | No real-model attacker evidence; scenarios are purpose-built regression attacks |
| Dynamic | [Strix](strix/results.json) | Not detected; extended review incomplete | Not detected; extended review incomplete | No filed vulnerability to classify as a false positive | Two runs: 136.48s, 43 metered requests, 4,285,688 tokens, $0.10901262 estimated | Turn budget exhausted; no C1/C2 PoC; missing SDK and no Docker socket; exit 0 does not mean complete |
| Dynamic | [Shannon](shannon/results.json) | Unassessed | Unassessed | No findings produced | Worker failed in 1.517s; CLI timed out at 120s; 1 model-validation call | Mandatory reachable web/API target preflight stopped source analysis; no synthetic target was created |
| LLM | [fabriek exploration](fabriek-exploration/results.md) | Partial source detection; SDK reachability left for review | Correct source detection | 0 findings on the supplied benign control | 97.319s; 3 DeepSeek calls; 45,556 tokens; provider cost unavailable | Two guided source ranges only; no SDK inspection or runtime proof; no separate output-token cap |
| LLM | [datadog-saist](datadog-saist/results.md) | Detected and model-verified with supplied SDK behaviour | Detected and model-verified | 0 findings on the supplied benign control | 16.244s; 3 forwarded calls and 18 blocked attempts; 16,208 tokens; provider cost unavailable | Bounded 9,129-byte bundle; C1 SDK fact supplied in prompt; location refinement skipped |

False-positive counts are limited to the stated controls. They are not
whole-repository precision measurements for the LLM candidates. No fixed
revision was identified, so no package claims a fixed-revision negative
control. Static PR 107 calibration covers the known assertion false positives;
it does not treat Copilot's functional documentation findings as vulnerabilities.

## Eyeball review order

1. [Shared ground truth](shared/README.md): inspect the two executable PoCs and
   their passing output. These establish the vulnerable behaviour independently
   of every candidate.
2. For each candidate, open its `README.md`, then the linked result sheet and
   `findings.md`. The README gives the exact invocation, prerequisites,
   isolation, and artifact locations.
3. Compare the custom static rules themselves:
   [CodeQL](codeql-custom/), [Opengrep](opengrep/rules/host_boundary.yml), and
   [Joern](joern/host_boundary.sc). Their detections test rules written for the
   known C1/C2 patterns, not unaided discovery.
4. Inspect the real engine evidence for the
   [attack harness](fabriek-attack-harness/): rendered pipelines, raw engine
   output, observations, and marker/canary files.
5. For the LLM candidates, compare the exact prompts with the raw responses.
   The supplied threat model and bounded source ranges are part of the test,
   not hidden context.
6. For Strix and Shannon, inspect the coverage and preflight records before
   interpreting zero findings. Neither produced a completed clean scan.

## Package index

| Leg | Candidate | Package |
| --- | --- | --- |
| Static | CodeQL custom queries | `codeql-custom/` |
| Static | Opengrep | `opengrep/` |
| Static | Joern | `joern/` |
| Dynamic | fabriek attack harness | `fabriek-attack-harness/` |
| Dynamic | Strix | `strix/` |
| LLM exploration | fabriek exploration pipeline | `fabriek-exploration/` |
| Dynamic | Shannon | `shannon/` |
| LLM exploration | datadog-saist | `datadog-saist/` |

Each package has a one-command reproduction or an exact recorded invocation.
LLM reproductions can make new paid requests. Reading the captured artifacts
does not require credentials or network access.
