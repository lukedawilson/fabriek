# Unit-6 (cloud-native direction) Requirement Verification Questions

Scope note: the direction brainstorm (planning-docs/068-cloud-native-three-mode-direction.md,
approved 2026-11-30) answered twelve direction questions. This file covers only the
remaining requirements-level gaps. Items deliberately NOT re-asked here (deferred to
Functional Design by the brainstorm): trigger model, fanout placement, SaaS substrate,
auth provider selection, workspace volume sizing, ACR mirroring mechanics.

Extension opt-ins: already resolved in aidlc-state.md under Extension Configuration
(all six extensions recorded from prior sessions). No opt-in questions are repeated here.

## Question 1
The direction doc defines three modes: local (unchanged), hosted SaaS (paying customers),
enterprise self-host (customer's own cloud). What should the requirements record state
as unit 6's scope?

A) Three modes are standing product requirements; unit-6 construction scope is the first
slice (AKS self-loop end-to-end + local path intact, tenancy seam designed now, SaaS
substrate/billing deferred)

B) Local + enterprise only; drop hosted SaaS from the requirements for now

C) First slice only; defer the other modes out of the requirements entirely until the
first slice proves out

D) Other (please describe after [Answer]: tag below)

[Answer]: A

## Question 2
For the internal AKS deployment (you + team), what concurrent-run ceiling should the
requirements state?

A) 1-10 concurrent runs (small team; keeps sizing concrete)

B) 10-50 concurrent runs (room for growth)

C) 50+ concurrent runs (elasticity is a stated requirement)

D) No quantified ceiling (correctness first; elasticity deferred)

E) Other (please describe after [Answer]: tag below)

[Answer]: D

## Question 3
If a worker pod dies mid-run (reschedule, node loss), what must happen?

A) Re-adopt and resume: another worker re-adopts the run and resumes from the last
completed step (aligns with the enabled Resiliency Baseline extension, retries and
recovery in scope)

B) Fail fast and visibly: the run fails with a clear status; no recovery requirement
in the first slice

C) Other (please describe after [Answer]: tag below)

[Answer]: A

## Question 4
The viz viewer-identity seam is designed from day one. For the internal AKS deployment,
what authentication is required on the submission API and viz in the first slice?

A) Cluster-network isolation only: identity seam implemented but no auth provider
enforced yet; auth provider selection stays deferred to FD

B) Static token: basic token auth required from the first slice

C) Full IdP auth: real authentication required from the first slice

D) Other (please describe after [Answer]: tag below)

[Answer]: A

## Question 5
The K8sBackend uses the existing digest-pinned GHCR images (dev/dev-dotnet/dotnet-browser).
What is the requirement for the cloud deployment's images?

A) Same GHCR digests: AKS pulls the exact same digests; no new image build pipeline;
mirroring only if a probe shows it is needed

B) ACR mirroring acceptable: mirror to ACR acceptable as long as digests are preserved
(probe in FD)

C) New cloud image pipeline acceptable: a separate cloud image build path is acceptable

D) Other (please describe after [Answer]: tag below)

[Answer]: A

## Question 6
"Local path intact" is the first-slice acceptance condition. How strict is the
requirement on the existing local-mode surface?

A) Format unchanged, CLI additive: pipeline.yaml format unchanged; the pipx CLI may
gain new subcommands/options but existing invocations keep working

B) Strictly no changes: no local-mode surface changes at all

C) Local mode may evolve: local mode may change if it simplifies the shared code, as
long as the loop still works on a Mac with Docker

D) Other (please describe after [Answer]: tag below)

[Answer]: A
