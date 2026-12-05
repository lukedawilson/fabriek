# Unit 6 - AKS proof of concept (COMPLETE AND SUCCESSFUL)

**Status:** COMPLETE AND SUCCESSFUL AS AN AKS PROOF OF CONCEPT, 2026-12-05.

**Release status:** NOT a production release. The implementation lives on the
`loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged. The
main-line product remains the local Docker path.

## What was proved

Unit 6 proved the cloud execution path end to end on a real AKS cluster:

- The control plane can be applied to AKS with digest-pinned images, a
  dedicated tenant secret, storage, and an operator-owned egress profile.
- A local submission reaches the submission API, is claimed by a worker, and
  executes through the Kubernetes-backed `Sandbox` implementation.
- Real agent steps run in step pods, with real model calls, real git clone and
  branch push against private GitHub repositories, and real artifact
  verification.
- The central cluster viz serves authenticated run data through the API.
- The local Docker path and the existing engine stage semantics remained
  usable in parallel during the proof of concept.

The evidence is the live AKS runs driven by `qa_cloud_e2e.py`, the cluster
control-plane manifests, and the full non-docker and docker-marked test gates
on the proof-of-concept branch.

## What this does not prove

- It is not a cloud fanout implementation. `qa_cloud_e2e.py` submits two
  independent runs; the local `qa-e2e.sh` fanout parent is still the only real
  fanout journey.
- The deployed central viz is a run browser, not the local live graph and
  stage-dropdown UI.
- The cluster path is a second control plane, not yet a backend adapter behind
  a shared orchestrator. It duplicates the worker lifecycle, state, clone and
  sync-back, and its own UI.
- It is not multi-tenant, not a hosted service, and not a release candidate.

## Decision

Unit 6 closes as a successful proof of concept. The branch is retained for
reference and will not be deployed. Unit 7 will design the shared product core
with pluggable local and cloud backends, keeping fanout and the viz on the
local machine for now. A later unit can move fanout and serving into the cloud.
